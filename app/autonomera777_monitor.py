import asyncio
import logging
import os
import re
from datetime import date, datetime

import httpx

from app.config import AUTONOMERA777_MONITOR_POLL_INTERVAL

from app.database import ensure_schema, save_message

from app.notifier import send_text

from app.plate_ai.parser import normalize_number
from app.plate_ai.service import build_number_message

from app.pricing.region_groups import CITY_MAPPING

logger = logging.getLogger(__name__)

AUTONOMERA777_API_URL = os.getenv(
    "AUTONOMERA777_API_URL",
    "http://autonomera777:8002",
)

LISTING_ID_RE = re.compile(r"/(\d+)$")


def extract_listing_id(url: str | None) -> int | None:
    if not url:
        return None

    match = LISTING_ID_RE.search(url)

    return int(match.group(1)) if match else None


def is_recent(date_str: str | None, max_age_days: int = 1) -> bool:
    """
    Лента "все объявления по городу" отсортирована не строго
    по свежести (продвигаемые объявления могут годами висеть
    в топе). Поэтому "id раньше не встречался" — недостаточное
    условие для уведомления, нужно ещё проверить дату
    размещения.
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


async def browse_city(
    client: httpx.AsyncClient,
    city_code: str,
) -> list[dict]:

    response = await client.post(
        f"{AUTONOMERA777_API_URL}/browse-new",
        json={"city": city_code},
    )

    response.raise_for_status()

    return response.json().get("offers", [])


async def seed_city(
    client: httpx.AsyncClient,
    city_name: str,
    city_code: str,
):
    """
    При первом запуске просто запоминаем текущие объявления,
    не отправляя по ним уведомления — чтобы не выгружать
    всю историю сразу.
    """

    try:
        offers = await browse_city(client, city_code)
    except Exception:
        logger.exception(
            "Autonomera777 initial browse failed: city=%s",
            city_name,
        )
        return

    for offer in offers:

        listing_id = extract_listing_id(offer.get("url"))

        if listing_id is None:
            continue

        save_message(
            "autonomera777",
            int(city_code),
            city_name,
            listing_id,
            offer.get("number"),
        )

    logger.info(
        "Autonomera777 monitor initial position: city=%s count=%s",
        city_name,
        len(offers),
    )


async def process_city(
    client: httpx.AsyncClient,
    city_name: str,
    city_code: str,
):
    try:
        offers = await browse_city(client, city_code)
    except Exception:
        logger.exception(
            "Autonomera777 browse failed: city=%s",
            city_name,
        )
        return

    for offer in offers:

        listing_id = extract_listing_id(offer.get("url"))

        if listing_id is None:
            continue

        db_id = save_message(
            "autonomera777",
            int(city_code),
            city_name,
            listing_id,
            offer.get("number"),
        )

        if db_id is None:
            # Уже обрабатывали это объявление раньше.
            continue

        if not is_recent(offer.get("date")):
            logger.info(
                "Skip stale listing (not recently posted): "
                "%s/%s date=%s",
                city_name,
                listing_id,
                offer.get("date"),
            )
            continue

        number = normalize_number(offer.get("number"))
        price = offer.get("price")

        if not number or price is None:
            continue

        message_text = await build_number_message(
            number,
            price,
            offer.get("url"),
        )

        if message_text is None:
            continue

        await send_text(message_text)

        logger.info(
            "Autonomera777 new listing processed: %s/%s -> %s",
            city_name,
            listing_id,
            number,
        )


async def run():
    ensure_schema()

    # 70, не 30 — см. app/pricing/aggregator.py.__init__ для причины.
    async with httpx.AsyncClient(timeout=70) as client:

        for city_name, city_code in CITY_MAPPING.items():
            await seed_city(client, city_name, city_code)

        logger.info(
            "Autonomera777 monitor started: cities=%s interval=%ss",
            list(CITY_MAPPING.keys()),
            AUTONOMERA777_MONITOR_POLL_INTERVAL,
        )

        while True:

            await asyncio.sleep(
                AUTONOMERA777_MONITOR_POLL_INTERVAL
            )

            for city_name, city_code in CITY_MAPPING.items():
                await process_city(client, city_name, city_code)


if __name__ == "__main__":

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
    )

    asyncio.run(run())
