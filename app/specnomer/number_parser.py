import re


# Российский автомобильный номер:
#
# А777АА777
# А777АА77
#
# Также поддерживаем * как wildcard:
#
# А777**
# А***АА***
# А777АА***
#
# Используем кириллицу.

NUMBER_PATTERN = re.compile(
    r"""
    (?<![А-ЯA-Z0-9])
    (
        [АВЕКМНОРСТУХ]
        [0-9*]{3}
        [АВЕКМНОРСТУХ*]{2}
        [0-9*]{2,3}
    )
    (?![А-ЯA-Z0-9])
    """,
    re.IGNORECASE | re.VERBOSE,
)


def normalize_number(number: str) -> str:
    """
    Нормализует номер.

    А 777 АА 777 -> А777АА777
    а777аа777    -> А777АА777
    """

    number = number.upper()

    number = number.replace(" ", "")
    number = number.replace("-", "")

    return number


def extract_number(text: str) -> str | None:

    if not text:
        return None

    match = NUMBER_PATTERN.search(text)

    if not match:
        return None

    number = match.group(1)

    return normalize_number(number)