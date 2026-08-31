"""
Собирает объявления со Specnomer/Autonomera777 и через попарную
OLS-регрессию оценивает вес каждого признака совпадения
(цифры / серия / первая буква / регион) в предсказании разницы
цен между двумя номерами — эмпирические веса для similarity
score вместо весов "на глаз".

Идея: если признак реально влияет на цену, у пар объявлений,
совпадающих по этому признаку, цены должны быть БЛИЖЕ друг
к другу, чем у случайных пар. Регрессия
    |log(price_i) - log(price_j)| ~ b0 + b1*digits_match
                                        + b2*series_match
                                        + b3*letter1_match
                                        + b4*region_match
даёт это напрямую: чем больше |b| (со знаком минус — совпадение
должно СОКРАЩАТЬ разницу), тем важнее признак.

Запуск (внутри контейнера с доступом к SPECNOMER_API_URL /
AUTONOMERA777_API_URL, например specnomer-monitor):

    docker exec specnomer_monitor python -m app.scripts.derive_similarity_weights
"""

import asyncio
import logging
import math
import os
import random
import time

import httpx

from app.plate_ai.parser import RUSSIAN_LETTERS, normalize_number

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)

logger = logging.getLogger(__name__)

SPECNOMER_API_URL = os.getenv(
    "SPECNOMER_API_URL",
    "http://specnomer:8000",
)

AUTONOMERA777_API_URL = os.getenv(
    "AUTONOMERA777_API_URL",
    "http://autonomera777:8002",
)

# 2 = Москва, 4 = Московская область (specnomer.org).
SPECNOMER_REGION2 = "2_4"

# 78 = Москва, 51 = Московская область (autonomera777.ru).
AUTONOMERA777_CITIES = ["78", "51"]

MOSCOW_REGION_CODES = {
    "77", "97", "99", "177", "197", "199", "777", "797", "799", "977", "997",
    "50", "90", "150", "190", "250", "550", "750", "790",
}

REQUEST_DELAY = 0.3

MAX_PAIRS = 200_000


# =============================================================
# Сбор данных
# =============================================================


async def fetch_specnomer_broad(client: httpx.AsyncClient, pages: int = 10) -> list[dict]:

    listings = []

    for page in range(pages):

        try:
            response = await client.post(
                f"{SPECNOMER_API_URL}/browse-new",
                json={"region2": SPECNOMER_REGION2, "page": page},
            )
            response.raise_for_status()
            results = response.json().get("results", [])
        except Exception:
            logger.exception("Specnomer broad fetch failed: page=%s", page)
            break

        if not results:
            break

        listings.extend(results)

        await asyncio.sleep(REQUEST_DELAY)

    logger.info("Specnomer broad: %s listings", len(listings))

    return listings


async def fetch_autonomera_broad(client: httpx.AsyncClient) -> list[dict]:

    listings = []

    for city in AUTONOMERA777_CITIES:

        try:
            response = await client.post(
                f"{AUTONOMERA777_API_URL}/browse-new",
                json={"city": city},
            )
            response.raise_for_status()
            offers = response.json().get("offers", [])
            listings.extend(offers)
        except Exception:
            logger.exception("Autonomera777 broad fetch failed: city=%s", city)

        await asyncio.sleep(REQUEST_DELAY)

    logger.info("Autonomera777 broad: %s listings", len(listings))

    return listings


async def fetch_specnomer_targeted(
    client: httpx.AsyncClient,
    masks: list[str],
) -> list[dict]:
    """
    /search ходит по всей России (region2 там не поддерживается),
    поэтому регион-фильтр применяем на своей стороне после сбора.
    """

    listings = []

    for mask in masks:

        try:
            response = await client.post(
                f"{SPECNOMER_API_URL}/search",
                json={"number": mask},
            )
            response.raise_for_status()
            results = response.json().get("results", [])
            listings.extend(results)
        except Exception:
            logger.exception("Specnomer targeted fetch failed: mask=%s", mask)

        await asyncio.sleep(REQUEST_DELAY)

    logger.info(
        "Specnomer targeted (%s masks): %s raw listings",
        len(masks),
        len(listings),
    )

    return listings


async def fetch_autonomera_targeted_digits(
    client: httpx.AsyncClient,
    digit_masks: list[str],
) -> list[dict]:

    listings = []

    for digits in digit_masks:

        for city in AUTONOMERA777_CITIES:

            try:
                response = await client.post(
                    f"{AUTONOMERA777_API_URL}/search-digits",
                    json={"number": digits, "city": city},
                )
                response.raise_for_status()
                listings.extend(response.json().get("offers", []))
            except Exception:
                logger.exception(
                    "Autonomera777 targeted digits fetch failed: digits=%s city=%s",
                    digits,
                    city,
                )

            await asyncio.sleep(REQUEST_DELAY)

    logger.info(
        "Autonomera777 targeted digits (%s masks): %s listings",
        len(digit_masks),
        len(listings),
    )

    return listings


async def fetch_autonomera_targeted_letters(
    client: httpx.AsyncClient,
    letter_masks: list[str],
) -> list[dict]:

    listings = []

    for letters in letter_masks:

        for city in AUTONOMERA777_CITIES:

            try:
                response = await client.post(
                    f"{AUTONOMERA777_API_URL}/search-letters",
                    json={"letters": letters, "city": city},
                )
                response.raise_for_status()
                listings.extend(response.json().get("offers", []))
            except Exception:
                logger.exception(
                    "Autonomera777 targeted letters fetch failed: letters=%s city=%s",
                    letters,
                    city,
                )

            await asyncio.sleep(REQUEST_DELAY)

    logger.info(
        "Autonomera777 targeted letters (%s masks): %s listings",
        len(letter_masks),
        len(listings),
    )

    return listings


async def fetch_specnomer_letter_masks(
    client: httpx.AsyncClient,
    letter_masks: list[str],
) -> list[dict]:
    """
    letter_masks: маски вида "L***SS" (буква1 + *** + серия).
    """

    listings = []

    for mask in letter_masks:

        try:
            response = await client.post(
                f"{SPECNOMER_API_URL}/search",
                json={"number": mask},
            )
            response.raise_for_status()
            listings.extend(response.json().get("results", []))
        except Exception:
            logger.exception(
                "Specnomer letter-mask fetch failed: mask=%s", mask
            )

        await asyncio.sleep(REQUEST_DELAY)

    logger.info(
        "Specnomer letter masks (%s masks): %s listings",
        len(letter_masks),
        len(listings),
    )

    return listings


def random_digit_masks(n: int) -> list[str]:
    # Немного "красивых" комбинаций (реально часто встречаются
    # в объявлениях -> больше объявлений на маску) + случайные.
    popular = ["777", "888", "999", "555", "111", "100", "200", "300"]
    picked = list(popular[: min(n, len(popular))])

    while len(picked) < n:
        picked.append(f"{random.randint(0, 999):03d}")

    return picked


def random_letter_masks(n: int) -> list[str]:
    letters = list(RUSSIAN_LETTERS)
    masks = set()

    while len(masks) < n:
        letter1 = random.choice(letters)
        series = random.choice(letters) + random.choice(letters)
        masks.add(letter1 + series)

    return list(masks)


# =============================================================
# Признаки и модель
# =============================================================


def extract_features(number: str) -> dict | None:

    normalized = normalize_number(number)

    if not normalized:
        return None

    return {
        "number": normalized,
        "letter1": normalized[0],
        "digits": normalized[1:4],
        "series": normalized[4:6],
        "region": normalized[6:],
    }


def parse_price(value) -> int | None:

    if value is None:
        return None

    if isinstance(value, (int, float)):
        return int(value) if value > 0 else None

    digits = "".join(ch for ch in str(value) if ch.isdigit())

    return int(digits) if digits else None


def collect_records(raw_listings: list[dict]) -> list[dict]:

    records = []
    seen = set()

    for item in raw_listings:

        price = parse_price(item.get("price"))

        if price is None or price <= 0:
            continue

        number = item.get("number")

        features = extract_features(number)

        if not features:
            continue

        key = (features["number"], price)

        if key in seen:
            continue

        seen.add(key)

        features["price"] = price

        records.append(features)

    return records


def solve_linear_system(matrix: list[list[float]], vector: list[float]) -> list[float]:
    """
    Гауссово исключение с выбором ведущего элемента.
    matrix: n x n, vector: n -> решение n x 1.
    """

    n = len(vector)

    augmented = [row[:] + [vector[i]] for i, row in enumerate(matrix)]

    for col in range(n):

        pivot_row = max(
            range(col, n),
            key=lambda r: abs(augmented[r][col]),
        )

        augmented[col], augmented[pivot_row] = augmented[pivot_row], augmented[col]

        pivot = augmented[col][col]

        if abs(pivot) < 1e-12:
            raise ValueError(
                "Матрица вырождена — недостаточно данных "
                "для оценки всех коэффициентов"
            )

        for j in range(col, n + 1):
            augmented[col][j] /= pivot

        for r in range(n):

            if r == col:
                continue

            factor = augmented[r][col]

            for j in range(col, n + 1):
                augmented[r][j] -= factor * augmented[col][j]

    return [augmented[i][n] for i in range(n)]


def fit_ols(rows: list[list[float]], targets: list[float]) -> tuple[list[float], float]:
    """
    OLS через нормальные уравнения: beta = (X^T X)^-1 X^T y.
    rows: список [1, x1, x2, x3, x4] на каждую пару.

    Возвращает (beta, r_squared).
    """

    n_features = len(rows[0])

    xtx = [[0.0] * n_features for _ in range(n_features)]
    xty = [0.0] * n_features

    for row, y in zip(rows, targets):

        for i in range(n_features):

            xty[i] += row[i] * y

            for j in range(n_features):
                xtx[i][j] += row[i] * row[j]

    beta = solve_linear_system(xtx, xty)

    mean_y = sum(targets) / len(targets)

    ss_tot = sum((y - mean_y) ** 2 for y in targets)

    ss_res = sum(
        (y - sum(b * x for b, x in zip(beta, row))) ** 2
        for row, y in zip(rows, targets)
    )

    r_squared = 1 - ss_res / ss_tot if ss_tot > 0 else 0.0

    return beta, r_squared


def build_pairs(records: list[dict]) -> list[dict]:

    n = len(records)

    all_pairs_count = n * (n - 1) // 2

    logger.info(
        "Records: %s -> possible pairs: %s",
        n,
        all_pairs_count,
    )

    if all_pairs_count <= MAX_PAIRS:

        index_pairs = [
            (i, j)
            for i in range(n)
            for j in range(i + 1, n)
        ]

    else:

        index_pairs = set()

        while len(index_pairs) < MAX_PAIRS:
            i = random.randrange(n)
            j = random.randrange(n)

            if i != j:
                index_pairs.add((min(i, j), max(i, j)))

        index_pairs = list(index_pairs)

    pairs = []

    for i, j in index_pairs:

        a, b = records[i], records[j]

        pairs.append(
            {
                "digits_match": int(a["digits"] == b["digits"]),
                "series_match": int(a["series"] == b["series"]),
                "letter1_match": int(a["letter1"] == b["letter1"]),
                "region_match": int(a["region"] == b["region"]),
                "log_gap": abs(math.log(a["price"]) - math.log(b["price"])),
            }
        )

    return pairs


def report(pairs: list[dict], label: str = ""):

    feature_names = [
        "digits_match",
        "series_match",
        "letter1_match",
        "region_match",
    ]

    for name in feature_names:
        count = sum(p[name] for p in pairs)
        logger.info(
            "[%s] Пар с %s=1: %s из %s (%.2f%%)",
            label,
            name,
            count,
            len(pairs),
            100 * count / len(pairs),
        )

    rows = [
        [1.0] + [float(p[name]) for name in feature_names]
        for p in pairs
    ]

    targets = [p["log_gap"] for p in pairs]

    beta, r_squared = fit_ols(rows, targets)

    intercept, b_digits, b_series, b_letter1, b_region = beta

    print()
    print("=" * 60)
    print(f"[{label}] Регрессия: |log(price_i) - log(price_j)| ~ признаки")
    print(f"[{label}] Пар в выборке: {len(pairs)}")
    print("=" * 60)
    print(f"Intercept (базовый разброс без совпадений): {intercept:.4f}")
    print(f"digits_match:  {b_digits:+.4f}")
    print(f"series_match:  {b_series:+.4f}")
    print(f"letter1_match: {b_letter1:+.4f}")
    print(f"region_match:  {b_region:+.4f}")
    print(f"R^2: {r_squared:.4f}")
    print()

    # Совпадение должно СОКРАЩАТЬ разброс цены -> ожидаем
    # отрицательные коэффициенты. Переводим в положительные
    # "веса" (0..100), нормируя по сумме модулей.
    raw_weights = {
        "digits": max(-b_digits, 0),
        "series": max(-b_series, 0),
        "letter1": max(-b_letter1, 0),
        "region": max(-b_region, 0),
    }

    total = sum(raw_weights.values())

    print("Эмпирические веса для similarity score (нормированы к 100):")

    if total <= 0:
        print(
            "  Не удалось выделить положительный эффект ни у одного "
            "признака — либо мало данных, либо признаки не влияют "
            "на цену в этой выборке."
        )
    else:
        for key, value in sorted(
            raw_weights.items(), key=lambda kv: -kv[1]
        ):
            print(f"  {key}: {round(100 * value / total)}")

    print("=" * 60)


# =============================================================
# main
# =============================================================


async def main():

    started = time.monotonic()

    async with httpx.AsyncClient(timeout=60) as client:

        digit_masks = random_digit_masks(10)
        letter_series_masks = random_letter_masks(10)

        specnomer_digit_masks = [f"*{d}**" for d in digit_masks]
        specnomer_letter_masks = [
            f"{m[0]}***{m[1]}{m[2]}" for m in letter_series_masks
        ]

        logger.info("Собираю широкую выборку...")

        broad_specnomer = await fetch_specnomer_broad(client, pages=20)
        broad_autonomera = await fetch_autonomera_broad(client)

        logger.info("Собираю прицельную выборку по цифрам...")

        targeted_specnomer_digits = await fetch_specnomer_targeted(
            client, specnomer_digit_masks
        )
        targeted_autonomera_digits = await fetch_autonomera_targeted_digits(
            client, digit_masks
        )

        logger.info("Собираю прицельную выборку по буквам...")

        targeted_specnomer_letters = await fetch_specnomer_letter_masks(
            client, specnomer_letter_masks
        )
        targeted_autonomera_letters = await fetch_autonomera_targeted_letters(
            client, letter_series_masks
        )

    # =========================================================
    # Отдельно: только широкая (случайная) выборка. Она НЕ
    # смещена сбором "все объявления с цифрами 777" и т.п. —
    # чистая проверка, не завышен ли вес региона из-за того,
    # что прицельные запросы batch'ат объявления, которые
    # заодно часто совпадают и по региону.
    # =========================================================

    broad_raw = broad_specnomer + broad_autonomera

    broad_records = collect_records(broad_raw)

    logger.info(
        "Широкая выборка: %s валидных записей из %s сырых",
        len(broad_records),
        len(broad_raw),
    )

    if len(broad_records) >= 20:
        broad_pairs = build_pairs(broad_records)
        report(broad_pairs, label="ТОЛЬКО ШИРОКАЯ ВЫБОРКА")
    else:
        logger.error(
            "Широкой выборки (%s записей) недостаточно для "
            "отдельной проверки региона.",
            len(broad_records),
        )

    # =========================================================
    # Полная выборка (широкая + прицельная) — как раньше.
    # =========================================================

    all_raw = broad_raw + (
        targeted_specnomer_digits
        + targeted_autonomera_digits
        + targeted_specnomer_letters
        + targeted_autonomera_letters
    )

    records = collect_records(all_raw)

    logger.info(
        "Итоговых валидных записей (номер+цена, без дублей): %s "
        "(сырых объявлений собрано: %s)",
        len(records),
        len(all_raw),
    )

    if len(records) < 20:
        logger.error(
            "Слишком мало данных для регрессии (%s записей). "
            "Проверь доступность SPECNOMER_API_URL/AUTONOMERA777_API_URL.",
            len(records),
        )
        return

    pairs = build_pairs(records)

    report(pairs, label="ПОЛНАЯ ВЫБОРКА (широкая + прицельная)")

    logger.info(
        "Готово за %.1f сек.",
        time.monotonic() - started,
    )


if __name__ == "__main__":
    asyncio.run(main())
