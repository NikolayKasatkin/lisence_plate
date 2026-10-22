import asyncio
import logging
import os

import httpx

from app.pricing.number_parser import (
    extract_number,
)
from app.pricing.schemas import (
    PriceOffer,
    PriceResult,
)

from app.pricing.region_groups import (
    filter_offers_by_source_region,
    filter_by_region_length,
)

from app.config import ENABLE_REGION_FILTER

from app.pricing.region_groups import (
    is_supported_region,
)

from statistics import median

from app.config import (
    ENABLE_DIGIT_MEDIAN,
)

from app.pricing.region_groups import get_autonomera_city, get_region

from app.config import (
    ENABLE_LETTER_MEDIAN,
    ENABLE_SERIES_MEDIAN,
)

from app.pricing.region_groups import (
    get_region_group,
)

logger = logging.getLogger(__name__)


SPECNOMER_URL = os.getenv(
    "SPECNOMER_API_URL",
    "http://specnomer:8000",
)

AUTONOMERA777_URL = os.getenv(
    "AUTONOMERA777_API_URL",
    "http://autonomera777:8002",
)


def _price_stats_with_numbers(priced_offers: list[PriceOffer]) -> dict:
    """
    Медиана/мин/макс + номер объявления, давшего каждое из этих
    значений — чтобы в сообщении было видно, на основе какого
    конкретно номера посчитана каждая цифра, а не только саму цифру.

    Для медианы при чётном количестве объявлений среднее двух
    центральных цен не совпадает ни с одной реальной ценой — в этом
    случае берём объявление с ценой, ближайшей к медиане (при
    нечётном количестве это совпадает с точным совпадением).
    """

    prices = [offer.price for offer in priced_offers]
    median_value = median(prices)

    min_offer = min(priced_offers, key=lambda o: o.price)
    max_offer = max(priced_offers, key=lambda o: o.price)
    median_offer = min(
        priced_offers,
        key=lambda o: abs(o.price - median_value),
    )

    return {
        "count": len(prices),
        "median": int(median_value),
        "median_number": median_offer.number,
        "min": min_offer.price,
        "min_number": min_offer.number,
        "max": max_offer.price,
        "max_number": max_offer.number,
        "prices": sorted(prices),
    }


class PriceAggregator:

    async def get_letter_statistics(
        self,
        source_number: str,
    ):

        if not ENABLE_LETTER_MEDIAN:
            return None

        letters = (
            source_number[0]
            + source_number[4]
            + source_number[5]
        )

        try:

            spec_mask = (
                f"{letters[0]}"
                f"***"
                f"{letters[1]}"
                f"{letters[2]}"
            )

            async with httpx.AsyncClient(
                timeout=self.timeout
            ) as client:

                response = await client.post(
                    f"{SPECNOMER_URL}/search",
                    json={
                        "number": spec_mask
                    },
                )

                response.raise_for_status()

                data = response.json()

            offers = []

            for item in data.get(
                "results",
                []
            ):

                offers.append(
                    PriceOffer(
                        source="Specnomer",
                        number=item.get(
                            "number"
                        ),
                        price=item.get(
                            "price"
                        ),
                        url=item.get(
                            "source_url"
                        ),
                        seller=item.get(
                            "seller_name"
                        ),
                    )
                )

            city = get_autonomera_city(
                source_number
            )

            autonomera_offers = (
                await self.request_autonomera777_letters(
                    letters,
                    city,
                )
            )

            offers.extend(
                autonomera_offers
            )

            offers = filter_offers_by_source_region(
                source_number=source_number,
                offers=offers,
            )

            offers = filter_by_region_length(
                source_number,
                offers,
            )

            logger.info(
                "Letter stats: Specnomer=%s Autonomera777=%s",
                len(data.get("results", [])),
                len(autonomera_offers),
            )

            priced_offers = [
                x
                for x in offers
                if x.price
            ]

            if not priced_offers:
                return None

            regions = sorted(
                {
                    get_region(x.number)
                    for x in priced_offers
                    if get_region(x.number)
                },
                key=int,
            )

            return {
                "letters": letters,
                "regions": regions,
                **_price_stats_with_numbers(priced_offers),
            }

        except Exception:

            logger.exception(
                "Letter statistics failed"
            )

            return None


    async def request_autonomera777_letters(
        self,
        letters: str,
        city: str | None = None,
    ):

        try:

            async with httpx.AsyncClient(
                timeout=self.timeout
            ) as client:

                response = await client.post(
                    f"{AUTONOMERA777_URL}/search-letters",
                    json={
                        "letters": letters,
                        "city": city,
                    },
                )

                response.raise_for_status()

                data = response.json()

            offers = []

            for item in data.get(
                "offers",
                []
            ):

                offers.append(
                    PriceOffer(
                        source="Autonomera777",
                        number=item.get("number"),
                        price=item.get("price"),
                        url=item.get("url"),
                        seller=item.get("seller"),
                    )
                )

            logger.info(
                "Autonomera777 letter search returned %s offers",
                len(offers),
            )

            return offers

        except Exception:

            logger.exception(
                "Autonomera777 letter search failed"
            )

            return []

    async def request_autonomera777_digits(
        self,
        digits: str,
        city: str | None = None,
    ):

        try:

            async with httpx.AsyncClient(
                timeout=self.timeout
            ) as client:

                response = await client.post(
                    f"{AUTONOMERA777_URL}/search-digits",
                    json={
                        "number": digits,
                        "city": city,
                    },
                )

                response.raise_for_status()

                data = response.json()

                logger.info(
                    "Autonomera777 digit search returned %s offers",
                    len(data.get("offers", [])),
                )

            offers = []

            for item in data.get(
                "offers",
                []
            ):

                offers.append(
                    PriceOffer(
                        source="Autonomera777",
                        number=item.get("number"),
                        price=item.get("price"),
                        url=item.get("url"),
                        seller=item.get("seller"),
                    )
                )

            return offers

        except Exception:

            logger.exception(
                "Autonomera777 digit search failed"
            )

            return []

    def __init__(self):
        # 70, не 30: autonomera777-сервис внутри ретраит до 6 попыток
        # по ~10с на дохлых нодах прокси (см. app/autonomera777/
        # client.py::_fetch_page) — 30с здесь обрубал запрос раньше,
        # чем ретраи сами успевали найти живую ноду.
        self.timeout = 70

    async def request_specnomer(
        self,
        client: httpx.AsyncClient,
        number: str,
    ) -> list[PriceOffer]:

        specnomer_number = number[:6]

        logger.info(
            "Specnomer search: %s -> %s",
            number,
            specnomer_number,
        )

        try:
            response = await client.post(
                f"{SPECNOMER_URL}/search",
                json={
                    "number": specnomer_number
                },
            )

            response.raise_for_status()

            data = response.json()

            offers = []

            if not data.get("found"):
                return offers

            for item in data.get("results", []):

                offers.append(
                    PriceOffer(
                        source="Specnomer",
                        number=item.get(
                            "number",
                            number,
                        ),
                        price=item.get(
                            "price"
                        ),
                        url=(
                            item.get("source_url")
                            or "https://specnomer.org/"
                        ),
                        seller=item.get(
                            "seller_name"
                        ),
                    )
                )

            return offers

        except Exception:
            logger.exception(
                "Specnomer request failed: %s",
                number,
            )

            return []

    async def request_autonomera777(
        self,
        client: httpx.AsyncClient,
        number: str,
    ) -> list[PriceOffer]:

        try:

            response = await client.post(
                f"{AUTONOMERA777_URL}/search",
                json={
                    "number": number
                },
            )

            response.raise_for_status()

            data = response.json()

            offers = []

            for item in data.get(
                "offers",
                []
            ):

                offers.append(
                    PriceOffer(
                        source="Autonomera777",
                        number=item.get(
                            "number",
                            number,
                        ),
                        price=item.get(
                            "price"
                        ),
                        url=item.get(
                            "url"
                        ),
                        seller=item.get(
                            "seller"
                        ),
                    )
                )

            return offers

        except Exception:

            logger.exception(
                "Autonomera777 request failed: %s",
                number,
            )

            return []

    async def search(
        self,
        number: str,
    ) -> PriceResult:

        if (
            ENABLE_REGION_FILTER
            and not is_supported_region(number)
        ):

            logger.info(
                "Region not supported: %s",
                number,
            )

            return PriceResult(
                requested_number=number,
                found=False,
                offers=[],
            )

        async with httpx.AsyncClient(
            timeout=self.timeout
        ) as client:

            specnomer_task = (
                self.request_specnomer(
                    client,
                    number,
                )
            )

            autonomera_task = (
                self.request_autonomera777(
                    client,
                    number,
                )
            )

            (
                specnomer_offers,
                autonomera_offers,
            ) = await asyncio.gather(
                specnomer_task,
                autonomera_task,
            )

        offers = (
            specnomer_offers
            + autonomera_offers
        )

        offers = filter_offers_by_source_region(
            source_number=number,
            offers=offers,
        )

        offers = filter_by_region_length(
            source_number=number,
            offers=offers,
        )

        return PriceResult(
            requested_number=number,
            found=bool(offers),
            offers=offers,
        )

    async def get_digit_statistics(
        self,
        source_number: str,
    ):
        """
        К222РВ977
        ↓
        *222**
        ↓
        статистика по одинаковым цифрам
        """

        if not ENABLE_DIGIT_MEDIAN:
            return None

        digits = source_number[1:4]

        mask = f"*{digits}**"

        try:

            async with httpx.AsyncClient(
                timeout=self.timeout
            ) as client:

                response = await client.post(
                    f"{SPECNOMER_URL}/search",
                    json={
                        "number": mask
                    },
                )

                response.raise_for_status()

                data = response.json()

            offers = []

            for item in data.get(
                "results",
                []
            ):

                offers.append(
                    PriceOffer(
                        source="Specnomer",
                        number=item.get(
                            "number"
                        ),
                        price=item.get(
                            "price"
                        ),
                        url=item.get(
                            "source_url"
                        ),
                        seller=item.get(
                            "seller_name"
                        ),
                    )
                )

            city = get_autonomera_city(
                source_number
            )

            autonomera_offers = (
                await self.request_autonomera777_digits(
                    digits,
                    city,
                )
            )

            offers.extend(
                autonomera_offers
            )

            logger.info(
                "Digit stats: Specnomer=%s Autonomera777=%s",
                len(data.get("results", [])),
                len(autonomera_offers),
            )

            offers = filter_offers_by_source_region(
                source_number=source_number,
                offers=offers,
            )

            offers = filter_by_region_length(
                source_number,
                offers,
            )

            specnomer_count = 0
            autonomera_count = 0

            for offer in offers:

                if offer.source == "Specnomer":
                    specnomer_count += 1

                elif offer.source == "Autonomera777":
                    autonomera_count += 1

            priced_offers = [
                offer
                for offer in offers
                if offer.price
            ]

            if not priced_offers:
                return None

            regions = sorted(
                {
                    get_region(offer.number)
                    for offer in priced_offers
                    if get_region(offer.number)
                },
                key=int,
            )

            return {
                "digits": digits,
                "specnomer_count": specnomer_count,
                "autonomera_count": autonomera_count,
                "regions": regions,
                **_price_stats_with_numbers(priced_offers),
            }

        except Exception:

            logger.exception(
                "Digit statistics failed: %s",
                source_number,
            )

            return None

aggregator = PriceAggregator()


async def enrich_text(
    text: str | None,
) -> str:

    number = extract_number(text)

    if not number:

        return (
            f"{text or ''}\n\n"
            "💰 Номер: не распознан"
        )

    result = await aggregator.search(
        number
    )

    lines = [
        text or "",
        "",
        f"💰 Номер: {number}",
    ]

    if not result.offers:

        lines.append(
            "❌ Не найден на сайте"
        )

        return "\n".join(lines)

    # Группируем по источникам.

    grouped = {}

    for offer in result.offers:

        grouped.setdefault(
            offer.source,
            [],
        ).append(offer)

    for source, offers in grouped.items():

        lines.extend(
            [
                "",
                f"🌐 {source}:",
            ]
        )

        for offer in offers:

            if offer.price is not None:

                price = (
                    f"{offer.price:,}"
                    .replace(",", " ")
                    + " ₽"
                )

                lines.append(
                    f"💵 {price}"
                )

            else:

                lines.append(
                    "💵 Цена не указана"
                )

            if offer.number:

                lines.append(
                    f"🚘 {offer.number}"
                )

            if offer.seller:

                lines.append(
                    f"👤 {offer.seller}"
                )

            if offer.url:

                lines.append(
                    f"🔗 {offer.url}"
                )

    return "\n".join(lines)


