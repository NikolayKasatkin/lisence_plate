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
)

from app.config import ENABLE_REGION_FILTER

from app.pricing.region_groups import (
    is_supported_region,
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


class PriceAggregator:

    def __init__(self):
        self.timeout = 30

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

        return PriceResult(
            requested_number=number,
            found=bool(offers),
            offers=offers,
        )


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