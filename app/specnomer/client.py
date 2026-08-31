import asyncio
import logging
from dataclasses import dataclass
from typing import Optional

import httpx


logger = logging.getLogger(__name__)

BASE_URL = "https://specnomer.org"
SEARCH_URL = f"{BASE_URL}/number/search/"


@dataclass
class SpecnomerListing:
    external_id: Optional[str]
    number: Optional[str]
    price: Optional[int]
    region: Optional[str]
    seller_name: Optional[str]
    seller_nick: Optional[str]
    date: Optional[str]
    mask: Optional[str]
    source_url: Optional[str] = None
    source: str = "specnomer.org"


class SpecnomerClient:

    def __init__(
        self,
        timeout: float = 30.0,
        request_delay: float = 0.5,
    ):
        self.timeout = timeout
        self.request_delay = request_delay

    @staticmethod
    def normalize_number(number: str) -> str:
        if not number:
            return ""

        number = number.upper().strip()

        # Убираем пробелы
        number = number.replace(" ", "")

        # Убираем дефисы
        number = number.replace("-", "")

        return number

    @staticmethod
    def parse_price(value) -> Optional[int]:

        if value is None:
            return None

        if isinstance(value, int):
            return value

        try:
            value = str(value)

            digits = "".join(
                char
                for char in value
                if char.isdigit()
            )

            return int(digits) if digits else None

        except (TypeError, ValueError):
            return None

    @staticmethod
    def parse_listing(
        item: dict,
    ) -> SpecnomerListing:

        external_id = item.get("hash")

        return SpecnomerListing(
            external_id=external_id,
            number=item.get("num"),
            price=SpecnomerClient.parse_price(
                item.get("price")
            ),
            region=item.get("regid"),
            seller_name=item.get("name"),
            seller_nick=item.get("nick"),
            date=item.get("date"),
            mask=item.get("mask"),
            source_url=(
                f"{BASE_URL}/n/{external_id}"
                if external_id
                else None
            ),
        )

    async def browse_new(
        self,
        region2: str = "2_4",
        page: int = 0,
    ) -> list[SpecnomerListing]:
        """
        Лента последних объявлений по региону, без фильтра
        по конкретному номеру — для мониторинга новых
        объявлений.

        region2="2_4": 2 = Москва, 4 = Московская область.
        """

        headers = {
            "User-Agent": (
                "Mozilla/5.0 "
                "(Macintosh; Intel Mac OS X 10_15_7) "
                "AppleWebKit/537.36 "
                "(KHTML, like Gecko) "
                "Chrome/151.0 Safari/537.36"
            ),
            "Accept": (
                "application/json, "
                "text/plain, */*"
            ),
            "Referer": (
                f"{BASE_URL}/number/search/"
            ),
        }

        payload = {
            "page": page,
            "u": "",
            "price_from": "0",
            "price_to": "100000000",
            "type": "sell",
            "number_type": "auto",
            "num": "*" * 8,
            "region2": region2,
            "price": "0;100000000",
            "sort": "",
        }

        logger.info(
            "Specnomer browse: region2=%s page=%s",
            region2,
            page,
        )

        async with httpx.AsyncClient(
            timeout=self.timeout,
            follow_redirects=True,
            headers=headers,
        ) as client:

            response = await client.post(
                SEARCH_URL,
                data=payload,
            )

            response.raise_for_status()

            data = response.json()

        items = data.get("ok", [])

        return [
            self.parse_listing(item)
            for item in items
            if isinstance(item, dict)
        ]

    async def search(
        self,
        number: str,
        max_pages: int = 10,
        region2: str = "",
    ) -> list[SpecnomerListing]:

        number = self.normalize_number(number)

        if not number:
            raise ValueError(
                "Номер не может быть пустым"
            )

        results: list[SpecnomerListing] = []

        headers = {
            "User-Agent": (
                "Mozilla/5.0 "
                "(Macintosh; Intel Mac OS X 10_15_7) "
                "AppleWebKit/537.36 "
                "(KHTML, like Gecko) "
                "Chrome/151.0 Safari/537.36"
            ),
            "Accept": (
                "application/json, "
                "text/plain, */*"
            ),
            "Referer": (
                f"{BASE_URL}/number/search/"
            ),
        }

        async with httpx.AsyncClient(
            timeout=self.timeout,
            follow_redirects=True,
            headers=headers,
        ) as client:

            for page in range(max_pages):

                payload = {
                    "page": page,
                    "u": "",
                    "price_from": "0",
                    "price_to": "100000000",
                    "type": "sell",
                    "number_type": "auto",
                    "num": number,
                    "region2": region2,
                    "price": "0;100000000",
                    "sort": "",
                }

                logger.info(
                    "Specnomer search: number=%s page=%s",
                    number,
                    page,
                )

                try:

                    response = await client.post(
                        SEARCH_URL,
                        data=payload,
                    )

                    response.raise_for_status()

                    data = response.json()

                except Exception:

                    # Сбой одной страницы не должен терять уже
                    # собранные — отдаём то, что успели набрать.
                    logger.exception(
                        "Specnomer search page failed: "
                        "number=%s page=%s, "
                        "возвращаю %s уже собранных результатов",
                        number,
                        page,
                        len(results),
                    )

                    break

                items = data.get("ok", [])

                if not items:
                    break

                for item in items:

                    if not isinstance(item, dict):
                        continue

                    results.append(
                        self.parse_listing(item)
                    )

                # Если результатов мало,
                # считаем, что это последняя страница.
                if len(items) < 20:
                    break

                if self.request_delay > 0:
                    await asyncio.sleep(
                        self.request_delay
                    )

        return results