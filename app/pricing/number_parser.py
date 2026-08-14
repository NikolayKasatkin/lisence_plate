import re


# Российский автомобильный номер:
#
# А777АА777
# А777АА77
#
# Также допускаем:
#
# А777АА
# А777**77
# А777АА***
#
# Для поиска нам прежде всего нужен
# нормальный номер из текста.


NUMBER_RE = re.compile(
    r"""
    (?<![А-ЯA-Z0-9])

    [АВЕКМНОРСТУХABEKMHOPCTYX]

    [0-9]{3}

    [АВЕКМНОРСТУХABEKMHOPCTYX]{2}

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
    )


def extract_number(text: str | None) -> str | None:
    if not text:
        return None

    match = NUMBER_RE.search(text)

    if not match:
        return None

    return normalize_number(
        match.group(0)
    )