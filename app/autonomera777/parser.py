import logging
import re
from urllib.parse import urljoin

from bs4 import BeautifulSoup


logger = logging.getLogger(__name__)


BASE_URL = "https://autonomera777.ru"


def parse_price(value: str) -> int | None:
    """
    '25 000 000 ₽' -> 25000000
    """

    if not value:
        return None

    digits = re.sub(
        r"[^\d]",
        "",
        value,
    )

    if not digits:
        return None

    return int(digits)


def parse_response(
    html: str,
) -> list[dict]:

    soup = BeautifulSoup(
        html,
        "html.parser",
    )

    offers = []

    items = soup.select(
        "a.table__tr.table__tr--td"
    )

    for item in items:

        try:

            # -------------------------------------------------
            # Номер
            # -------------------------------------------------

            number = (
                item.get("title")
                or ""
            ).strip()

            if not number:
                continue

            # -------------------------------------------------
            # URL объявления
            # -------------------------------------------------

            href = (
                item.get("href")
                or ""
            ).strip()

            if href:
                url = urljoin(
                    BASE_URL,
                    href,
                )
            else:
                url = BASE_URL

            # -------------------------------------------------
            # Дата
            # -------------------------------------------------

            date_node = item.select_one(
                ".table-date span"
            )

            advert_date = (
                date_node.get_text(
                    " ",
                    strip=True,
                )
                if date_node
                else None
            )

            # -------------------------------------------------
            # Цена
            # -------------------------------------------------

            price_node = item.select_one(
                ".table-price"
            )

            price = None

            if price_node:
                price = parse_price(
                    price_node.get_text(
                        " ",
                        strip=True,
                    )
                )

            # -------------------------------------------------
            # Продавец
            # -------------------------------------------------

            seller_node = item.select_one(
                ".table-user__name"
            )

            seller = (
                seller_node.get_text(
                    " ",
                    strip=True,
                )
                if seller_node
                else None
            )

            offers.append(
                {
                    "number": number,
                    "price": price,
                    "date": advert_date,
                    "seller": seller,
                    "url": url,
                }
            )

        except Exception:

            logger.exception(
                "Failed to parse Autonomera777 item"
            )

    logger.info(
        "Autonomera777 parsed offers: %s",
        len(offers),
    )

    return offers