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

def extract_number(text: str | None) -> str | None:
    if not text:
        return None

    match = NUMBER_RE.search(text)

    if not match:
        return None

    return normalize_number(
        match.group(0)
    )

# Тесты
test_texts = [
    "а 777 аа 99",
    "А777АА777",
    "а 777 аа 777",
    "А 777 АА 99",
    "номер а 777 аа 99 машины",
    "А-777-АА-99",
]

for text in test_texts:
    result = extract_number(text)
    print(f"'{text}' -> '{result}'")