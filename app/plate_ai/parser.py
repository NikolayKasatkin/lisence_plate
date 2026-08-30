import json
import re


RUSSIAN_LETTERS = "АВЕКМНОРСТУХ"

LATIN_TO_RUSSIAN = {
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


def normalize_number(number):
    if not number:
        return None

    number = str(number).upper().strip()

    number = "".join(
        LATIN_TO_RUSSIAN.get(char, char)
        for char in number
    )

    number = re.sub(
        r"[^А-Я0-9]",
        "",
        number,
    )

    pattern = (
        rf"^[{RUSSIAN_LETTERS}]"
        rf"\d{{3}}"
        rf"[{RUSSIAN_LETTERS}]{{2}}"
        rf"\d{{2,3}}$"
    )

    if not re.fullmatch(pattern, number):
        return None

    return number


PLATE_CANDIDATE_LETTERS = "АВЕКМНОРСТУХABEKMHOPCTYX"

PLATE_CANDIDATE_RE = re.compile(
    rf"""
    (?<![A-ZА-Я0-9])
    [{PLATE_CANDIDATE_LETTERS}]
    \s*
    \d{{3}}
    \s*
    [{PLATE_CANDIDATE_LETTERS}]{{2}}
    \s*
    \d{{2,3}}
    (?![A-ZА-Я0-9])
    """,
    re.IGNORECASE | re.VERBOSE,
)


def find_candidate_numbers(text):
    """
    Дешёвый локальный regex-фильтр: находит подстроки,
    похожие на номер, без обращения к OpenRouter.
    """

    if not text:
        return []

    clean_text = re.sub(
        r"<[^>]+>",
        " ",
        text,
    ).upper()

    numbers = []
    seen = set()

    for match in PLATE_CANDIDATE_RE.findall(clean_text):

        number = normalize_number(
            re.sub(r"\s+", "", match)
        )

        if number and number not in seen:
            seen.add(number)
            numbers.append(number)

    return numbers


def find_candidate_positions(text):
    """
    Как find_candidate_numbers, но сохраняет позицию каждого
    вхождения (без дедупа) — нужно, чтобы разбить текст на
    сегменты "от этого номера до следующего" и искать цену
    для каждого номера отдельно, а не по всему тексту сразу.

    Возвращает (clean_text, [(start, end, number), ...]) —
    позиции относятся к clean_text (после upper()/удаления
    HTML-тегов), а не к исходному text, поэтому сегменты нужно
    вырезать именно из clean_text.
    """

    if not text:
        return "", []

    clean_text = re.sub(
        r"<[^>]+>",
        " ",
        text,
    ).upper()

    positions = []

    for match in PLATE_CANDIDATE_RE.finditer(clean_text):

        number = normalize_number(
            re.sub(r"\s+", "", match.group(0))
        )

        if number:
            positions.append(
                (match.start(), match.end(), number)
            )

    return clean_text, positions


def extract_json(text):
    if not text:
        return {}

    text = text.strip()

    text = re.sub(
        r"^```json\s*",
        "",
        text,
        flags=re.IGNORECASE,
    )

    text = re.sub(
        r"\s*```$",
        "",
        text,
    )

    try:
        return json.loads(text)

    except json.JSONDecodeError:
        pass

    match = re.search(
        r"\{.*\}",
        text,
        flags=re.DOTALL,
    )

    if not match:
        return {}

    try:
        return json.loads(
            match.group(0)
        )
    except json.JSONDecodeError:
        return {}


def normalize_price(price):
    if price is None:
        return None

    try:
        if isinstance(price, str):
            price = (
                price
                .replace(" ", "")
                .replace("\u00a0", "")
                .replace(",", ".")
            )

        return int(float(price))

    except (ValueError, TypeError):
        return None


def parse_llm_response(text):
    data = extract_json(text)

    raw_numbers = data.get("numbers")

    if not isinstance(raw_numbers, list):
        raw_numbers = []

    numbers = []

    seen = set()

    for item in raw_numbers:

        if not isinstance(item, dict):
            continue

        number = (
            item.get("number")
            or item.get("номер")
        )

        number = normalize_number(number)

        if not number:
            continue

        # Не допускаем дубли
        if number in seen:
            continue

        seen.add(number)

        price = (
            item.get("price")
            if "price" in item
            else item.get("цена")
        )

        currency = (
            item.get("currency")
            if "currency" in item
            else item.get("валюта")
        )

        price = normalize_price(price)

        numbers.append(
            {
                "number": number,
                "price": price,
                "currency": currency or (
                    "RUB"
                    if price is not None
                    else None
                ),
            }
        )

    return {
        "numbers": numbers
    }