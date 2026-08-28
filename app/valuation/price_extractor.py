import re


def extract_price(text: str) -> int | None:

    text = text.lower()

    patterns = [

        # 1.5 млн
        r"(\d+(?:[.,]\d+)?)\s*млн",

        # 500 тыс
        r"(\d+(?:[.,]\d+)?)\s*тыс",

        # 500к
        r"(\d+(?:[.,]\d+)?)\s*к\b",

        # 1 000 000 ₽
        r"(\d[\d\s]{3,})\s*(?:₽|руб|р\b)",

        # 1 000 000
        r"(\d{1,3}(?:\s\d{3})+)",

        # 1.000.000
        r"(\d{1,3}(?:\.\d{3})+)",

        # 1000000
        r"(\d{5,})",
    ]

    for pattern in patterns:

        match = re.search(pattern, text)

        if not match:
            continue

        value = match.group(1)

        if "млн" in match.group(0):
            return int(float(value.replace(",", ".")) * 1_000_000)

        if "тыс" in match.group(0):
            return int(float(value.replace(",", ".")) * 1_000)

        if "к" in match.group(0):
            return int(float(value.replace(",", ".")) * 1_000)

        value = value.replace(" ", "")
        value = value.replace(".", "")
        value = value.replace(",", "")

        MIN_PLATE_PRICE = 10_000
        MAX_PLATE_PRICE = 100_000_000

        price = int(value)

        if not (
            MIN_PLATE_PRICE
            <= price
            <= MAX_PLATE_PRICE
        ):
            return None

        return price
    
    return None