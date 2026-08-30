import asyncio
import logging
import os
from datetime import date, datetime

import httpx

from app.config import SPECNOMER_MONITOR_POLL_INTERVAL

from app.notifier import send_text

from app.plate_ai.parser import normalize_number
from app.plate_ai.service import build_number_message

from app.specnomer.repository import SpecnomerRepository

logger = logging.getLogger(__name__)

SPECNOMER_API_URL = os.getenv(
    "SPECNOMER_API_URL",
    "http://specnomer:8000",
)

# 2 = Москва, 4 = Московская область.
REGION_FILTER = "2_4"

# specnomer.org не отдаёт прямую ссылку на конкретное
# объявление (source_url всегда пуст) — используем то же
# общее fallback-значение, что и остальной пайплайн.
FALLBACK_SOURCE_URL = "https://specnomer.org/"

repository = SpecnomerRepository()


def is_recent(date_str: str | None, max_age_days: int = 1) -> bool:
    """
    "Новое для нашей базы" (external_id раньше не встречался)
    не значит "реально свежее" — окно /browse-new не гарантирует
    строгую сортировку по времени. Проверяем ещё и дату.
    """

    if not date_str:
        return False

    try:
        listing_date = datetime.strptime(
            date_str.strip(),
            "%d.%m.%Y",
        ).date()
    except (ValueError, TypeError):
        return False

    return (date.today() - listing_date).days <= max_age_days


async def browse(client: httpx.AsyncClient) -> list[dict]:

    response = await client.post(
        f"{SPECNOMER_API_URL}/browse-new",
        json={
            "region2": REGION_FILTER,
            "page": 0,
        },
    )

    response.raise_for_status()

    return response.json().get("results", [])


async def seed(client: httpx.AsyncClient):
    """
    При первом запуске просто запоминаем текущие объявления
    (через дедуп по external_id), не отправляя по ним
    уведомления — чтобы не выгружать всю историю сразу.
    """

    try:
        items = await browse(client)
    except Exception:
        logger.exception("Specnomer initial browse failed")
        return

    repository.mark_new(items)

    logger.info(
        "Specnomer monitor initial position: count=%s",
        len(items),
    )


async def process(client: httpx.AsyncClient):

    try:
        items = await browse(client)
    except Exception:
        logger.exception("Specnomer browse failed")
        return

    new_items = repository.mark_new(items)

    for item in new_items:

        if not is_recent(item.get("date")):
            logger.info(
                "Skip stale listing (not recently posted): "
                "%s date=%s",
                item.get("external_id"),
                item.get("date"),
            )
            continue

        number = normalize_number(item.get("number"))
        price = item.get("price")

        if not number or price is None:
            continue

        source = (
            item.get("source_url")
            or FALLBACK_SOURCE_URL
        )

        message_text = await build_number_message(
            number,
            price,
            source,
        )

        if message_text is None:
            continue

        await send_text(message_text)

        logger.info(
            "Specnomer new listing processed: %s -> %s",
            item.get("external_id"),
            number,
        )


async def run():

    async with httpx.AsyncClient(timeout=30) as client:

        await seed(client)

        logger.info(
            "Specnomer monitor started: region2=%s interval=%ss",
            REGION_FILTER,
            SPECNOMER_MONITOR_POLL_INTERVAL,
        )

        while True:

            await asyncio.sleep(
                SPECNOMER_MONITOR_POLL_INTERVAL
            )

            await process(client)


if __name__ == "__main__":

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
    )

    asyncio.run(run())
