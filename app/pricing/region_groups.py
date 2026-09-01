import re

from app.config import ALLOWED_REGIONS
from app.pricing.schemas import PriceOffer

REGION_GROUPS = {
    "moscow": {
        "77", "97", "99",
        "177", "197", "199",
        "777", "797", "799", "977", "997",
    },

    "moscow_oblast": {
        "50", "90",
        "150", "190", "250", "550",
        "750", "790",
    },
}

CITY_MAPPING = {
    "moscow": "78",
    "moscow_oblast": "51",
}


def get_autonomera_city(number: str) -> str | None:

    group = get_region_group(number)

    if not group:
        return None

    return CITY_MAPPING.get(group)


def get_region(number: str) -> str | None:
    """
    А111АА777 -> 777
    А111АА50  -> 50
    """

    if not number:
        return None

    match = re.search(r"(\d{2,3})$", number)

    if not match:
        return None

    return match.group(1)


def get_region_group(number: str) -> str | None:
    region = get_region(number)

    if not region:
        return None

    for group_name, regions in REGION_GROUPS.items():

        if region in regions:
            return group_name

    return None


def filter_offers_by_source_region(
    source_number: str,
    offers: list,
):
    """
    Если исходный номер московский,
    оставляем только московские предложения.
    """

    source_group = get_region_group(
        source_number
    )

    if not source_group:
        return offers

    allowed_regions = REGION_GROUPS[
        source_group
    ]

    import logging

    logger = logging.getLogger(__name__)

    filtered = []

    for offer in offers:

        offer_region = get_region(
            offer.number
        )

        if not offer_region:
            continue

        if offer_region in allowed_regions:
            filtered.append(
                offer
            )

    logger.info(
        "Region filter: %s -> %s offers",
        source_number,
        len(filtered),
    )

    return filtered

def is_supported_region(number: str) -> bool:
    return get_region_group(number) is not None


def is_allowed_region(number: str) -> bool:
    """
    Уже более узкий фильтр, чем is_supported_region — конкретный
    список кодов (ALLOWED_REGIONS в .env), которые реально стоит
    слать в бота, а не просто "любой код из группы Москва/область".
    """

    region = get_region(number)

    return region is not None and region in ALLOWED_REGIONS

def get_series(number: str) -> str:
    """
    А222СК50 -> АСК
    """

    if len(number) < 6:
        return ""

    return (
        number[0]
        + number[4]
        + number[5]
    )

def filter_by_region_length(
    source_number: str,
    offers: list[PriceOffer],
) -> list[PriceOffer]:

    source_region_len = len(
        ''.join(filter(str.isdigit, source_number[6:]))
    )

    result = []

    for offer in offers:

        if not offer.number:
            continue

        offer_region = ''.join(
            filter(str.isdigit, offer.number[6:])
        )

        if len(offer_region) == source_region_len:
            result.append(offer)

    return result