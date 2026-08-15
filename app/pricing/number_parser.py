import re


NUMBER_RE = re.compile(
    r"""
    (?<![А-ЯA-Z0-9])

    [АВЕКМНОРСТУХABEKMHOPCTYX]
    \s*
    [0-9]{3}
    \s*
    [АВЕКМНОРСТУХABEKMHOPCTYX]{2}
    \s*
    [0-9]{2,3}

    (?![А-ЯA-Z0-9])
    """,
    re.IGNORECASE | re.VERBOSE,
)


def normalize_number(number: str) -> str:
    return (
        number
        .upper()
        .replace(" ", "")
        .replace("-", "")
        .replace("\t", "")
        .replace("\n", "")
    )


def extract_numbers(
    text: str | None,
) -> list[str]:
    """
    Извлекает ВСЕ номера из текста.

    Например:

    А111АА111
    В222ВВ222

    вернёт:

    [
        "А111АА111",
        "В222ВВ222",
    ]
    """

    if not text:
        return []

    numbers = []
    seen = set()

    for match in NUMBER_RE.finditer(text):

        number = normalize_number(
            match.group(0)
        )

        if number and number not in seen:

            seen.add(number)
            numbers.append(number)

    return numbers


def extract_number(
    text: str | None,
) -> str | None:
    """
    Старый метод.

    Возвращает только первый найденный номер.
    Оставляем для совместимости со старым кодом.
    """

    numbers = extract_numbers(text)

    if not numbers:
        return None

    return numbers[0]


# ============================================================
# Тесты
# ============================================================

if __name__ == "__main__":

    test_texts = [
        "а 777 аа 99",
        "А777АА777",
        "а 777 аа 777",
        "А 777 АА 99",
        "номер а 777 аа 99 машины",
        "А-777-АА-99",

        # Несколько номеров
        """
        А111АА111

        В222ВВ222
        """,

        # Дубликаты
        """
        А111АА111
        В222ВВ222
        А111АА111
        """,
    ]

    for text in test_texts:

        print("=" * 50)
        print(text)

        print(
            "Первый:",
            extract_number(text),
        )

        print(
            "Все:",
            extract_numbers(text),
        )