import logging
import re

from app.plate_ai.client import recognize_photos
from app.pricing.aggregator import aggregator

from app.config import ENABLE_REGION_FILTER

from app.pricing.region_groups import (
    is_supported_region,
)

from app.valuation.price_extractor import extract_price
from app.valuation.llm_price_extractor import extract_price_llm
from app.valuation.undervalued_detector import is_undervalued

logger = logging.getLogger(__name__)


PLATE_PATTERN = re.compile(
    r"(?i)"
    r"[АВЕКМНОРСТУХABEKMHOPCTYX]"
    r"\d{3}"
    r"[АВЕКМНОРСТУХABEKMHOPCTYX]{2}"
    r"\d{2,3}"
)


def normalize_number(number: str) -> str:
    """
    Приводит номер к русским буквам.
    """

    if not number:
        return ""

    number = number.upper().strip()

    replacements = {
        "A": "А",
        "B": "В",
        "E": "Е",
        "K": "К",
        "M": "М",
        "H": "Н",
        "O": "О",
        "P": "Р",
        "C": "С",
        "T": "Т",
        "Y": "У",
        "X": "Х",
    }

    return "".join(
        replacements.get(
            char,
            char,
        )
        for char in number
    )


def extract_numbers_from_text(text: str) -> list[str]:
    """
    Извлекает ВСЕ российские госномера из текста.

    Поддерживает:
        А111АА111
        А111АА11

    Также допускает:
        А 111 АА 111
        А111 АА111
        а111аа111
    """

    if not text:
        return []

    # Убираем HTML, если он уже появился в тексте
    clean_text = re.sub(
        r"<[^>]+>",
        " ",
        text,
    )

    # Убираем markdown/лишние символы,
    # но сохраняем буквы и цифры.
    clean_text = clean_text.upper()

    # Разрешённые российские буквы
    letters = "АВЕКМНОРСТУХABEKMHOPCTYX"

    pattern = re.compile(
        rf"""
        (?<![A-ZА-Я0-9])

        [{letters}]
        \s*
        \d{{3}}
        \s*
        [{letters}]{{2}}
        \s*
        \d{{2,3}}

        (?![A-ZА-Я0-9])
        """,
        re.IGNORECASE | re.VERBOSE,
    )

    matches = pattern.findall(
        clean_text
    )

    result = []
    seen = set()

    for match in matches:

        # Убираем пробелы
        number = re.sub(
            r"\s+",
            "",
            match,
        )

        number = normalize_number(
            number
        )

        if (
            number
            and number not in seen
        ):

            seen.add(number)
            result.append(number)

    return result


async def enrich_text_with_ai(
    text: str,
    media=None,
) -> tuple[str, list[str]]:

    text = text or ""

    # =========================================================
    # 1. Ищем номера в тексте
    # =========================================================

    numbers = extract_numbers_from_text(
        text
    )

    # =========================================================
    # 2. Если в тексте номера нет,
    #    проверяем фотографии через AI
    # =========================================================

    if not numbers and media:

        try:

            ai_numbers = await recognize_photos(
                media
            )

        except Exception:

            logger.exception(
                "Plate AI failed"
            )

            ai_numbers = []

        seen = set(numbers)

        for item in ai_numbers:

            # AI может вернуть:
            #
            # {"number": "А001АА99"}
            #
            # или просто:
            #
            # "А001АА99"

            if isinstance(
                item,
                str,
            ):

                number = item

            else:

                number = item.get(
                    "number"
                )

            number = normalize_number(
                number
            )

            if (
                number
                and number not in seen
            ):

                seen.add(number)
                numbers.append(number)

    # =========================================================
    # 3. Номеров нет вообще
    # =========================================================

    if not numbers:

        return (
            text,
            [
                "🚘 Номер: не распознан"
            ],
        )

    # =========================================================
    # 4. Проверяем каждый номер
    #    через существующий агрегатор
    # =========================================================

    footers = []

    for number in numbers:

        if (
            ENABLE_REGION_FILTER
            and not is_supported_region(number)
        ):

            logger.info(
                "Skip unsupported region: %s",
                number,
            )

            return (
                text,
                [],
            )

        try:

            result = await aggregator.search(
                number
            )

            footer = format_result(
                number,
                result,
            )

            stats = await aggregator.get_digit_statistics(
                number
            )

            letter_stats = (
                await aggregator.get_letter_statistics(
                    number
                )
            )

            post_price = extract_price(text)

            if post_price is None:
                try:
                    post_price = await extract_price_llm(text)
                except Exception:
                    logger.exception(
                        "Price extraction failed"
                    )
                    post_price = None

            logger.info(
                "Detected price: %s",
                post_price,
            )

            is_good = True
            valuation = None

            if post_price is not None:

                is_good, valuation = is_undervalued(
                    post_price,
                    stats,
                    letter_stats,
                )

                if not is_good:

                    logger.info(
                        "Filtered number %s. Price=%s",
                        number,
                        post_price,
                    )

                    continue

            if stats:

                footer += (
                    "\n\n"
                    "📊 Аналитика\n\n"
                    f"Цифры: {stats['digits']}\n"
                    # f"Количество предложений: {stats['count']}\n"
                    # f"Specnomer: {stats['specnomer_count']}\n"
                    # f"Autonomera777: {stats['autonomera_count']}\n\n"
                    f"Медиана: {stats['median']:,} ₽\n"
                    f"Мин: {stats['min']:,} ₽\n"
                    f"Макс: {stats['max']:,} ₽"
                )

                footer = footer.replace(
                    ",",
                    " ",
                )

            if letter_stats:

                footer += (
                    "\n\n"
                    # "🔤 Аналитика по буквам\n\n"
                    f"Буквы: {letter_stats['letters']}\n"
                    # f"Количество предложений: {letter_stats['count']}\n"
                    f"Медиана: {letter_stats['median']:,} ₽\n"
                    f"Мин: {letter_stats['min']:,} ₽\n"
                    f"Макс: {letter_stats['max']:,} ₽"
                )

            if post_price is not None:

                footer += (
                    "\n\n"
                    f"💰 Цена: {post_price:,} ₽"
                )

            else:

                footer += (
                    "\n\n"
                    "💰 Цена: не найдена"
                )

            footer = footer.replace(
                ",",
                " ",
            )

            if valuation:

                footer += "\n\n📈 К медиане:\n"

                if valuation.get("digit"):

                    footer += (
                        f"\nЦифры: "
                        f"{valuation['digit']['icon']} "
                        f"{valuation['digit']['diff']}%"
                    )

                if valuation.get("letter"):

                    footer += (
                        f"\nБуквы: "
                        f"{valuation['letter']['icon']} "
                        f"{valuation['letter']['diff']}%"
                    )

            footer = footer.replace(
                ",",
                " ",
            )

            footers.append(
                footer
            )

        except Exception:

            logger.exception(
                "Error searching number: %s",
                number,
            )

            footers.append(
                "\n".join(
                    [
                        f"🚘 Номер: {number}",
                        "❌ Не найден на сайте",
                    ]
                )
            )

    if not footers:

        logger.info(
            "Message filtered by valuation"
        )

        return (
            text,
            [],
        )

    return (
        text,
        footers,
    )


def format_result(
    number: str,
    result,
) -> str:
    """
    Формирует footer для одного номера.
    """

    lines = [
        f"🚘 Номер: {number}",
    ]

    # =========================================================
    # Ничего не нашли
    # =========================================================

    if not result.offers:

        lines.append(
            "❌ Не найден на сайте"
        )

        return "\n".join(lines)

    # =========================================================
    # Группируем предложения по сайтам
    # =========================================================

    grouped = {}

    for offer in result.offers:

        grouped.setdefault(
            offer.source,
            [],
        ).append(
            offer
        )

    # =========================================================
    # Выводим результаты
    # =========================================================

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