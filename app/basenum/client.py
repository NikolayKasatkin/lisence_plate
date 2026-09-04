import logging
import re

import httpx

from app.pricing.region_groups import REGION_GROUPS

logger = logging.getLogger(__name__)

BASE_URL = "https://basenum.ru"

PLATE_RE = re.compile(
    r"^([АВЕКМНОРСТУХ])(\d)(\d)(\d)([АВЕКМНОРСТУХ])([АВЕКМНОРСТУХ])(\d{2,3})$"
)

# Basenum.ru принимает регион только как человекочитаемое имя
# (region_name) плюс сам код (region_code) — без имени форма отвечает
# "номер введён не полностью", даже если код указан.
REGION_NAMES = {
    "moscow": "Москва",
    "moscow_oblast": "Московская область",
}

VALUE_RE = re.compile(
    r'<div class="estimate-result">.*?<div class="value">\s*'
    r"≈?\s*([\d\s]+)\s*₽"
    r"</div>",
    re.DOTALL,
)

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 "
        "(Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 "
        "(KHTML, like Gecko) "
        "Chrome/151.0 Safari/537.36"
    ),
    "Accept": (
        "text/html,application/xhtml+xml,"
        "application/xml;q=0.9,*/*;q=0.8"
    ),
    "Referer": BASE_URL + "/estimate/",
}


def parse_plate(number: str) -> dict | None:
    """
    М803ММ150 -> {letter1: М, digit1: 8, digit2: 0, digit3: 3,
    letter2a: М, letter2b: М, region_code: 150,
    region_name: "Московская область"}

    None, если номер не в формате буква-3цифры-2буквы-регион, либо
    регион не Москва/область (единственные регионы, которые бот
    вообще показывает — см. ALLOWED_REGIONS в app/config.py).
    """

    match = PLATE_RE.match(number or "")

    if not match:
        return None

    letter1, digit1, digit2, digit3, letter2a, letter2b, region = match.groups()

    for group_name, region_name in REGION_NAMES.items():

        if region in REGION_GROUPS.get(group_name, set()):

            return {
                "letter1": letter1,
                "digit1": digit1,
                "digit2": digit2,
                "digit3": digit3,
                "letter2a": letter2a,
                "letter2b": letter2b,
                "region_code": region,
                "region_name": region_name,
            }

    return None


class BasenumClient:

    def __init__(self, timeout: int = 30):
        self.timeout = timeout

    async def estimate(self, number: str) -> int | None:
        """
        Рыночная оценка (медиана по похожим объявлениям) с
        basenum.ru/estimate/ для одного номера.

        None: номер не Москва/область, сайт недоступен, либо по
        номеру недостаточно данных (страница отвечает "empty-state"
        вместо блока estimate-result).
        """

        params = parse_plate(number)

        if not params:
            return None

        params["vehicle_type"] = "car"

        async with httpx.AsyncClient(
            timeout=self.timeout,
            follow_redirects=True,
            headers=HEADERS,
        ) as client:

            response = await client.get(
                f"{BASE_URL}/estimate/",
                params=params,
            )

            response.raise_for_status()

            html = response.text

        match = VALUE_RE.search(html)

        if not match:
            return None

        try:
            return int(
                match.group(1)
                .replace(" ", "")
                .replace("\xa0", "")
            )
        except ValueError:
            return None
