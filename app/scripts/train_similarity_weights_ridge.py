"""
Подход Б: та же попарная регрессия |log(p_i)-log(p_j)| ~ признаки
совпадения, что в analyze_price_patterns.py (блок B), но вместо
обычного OLS — RidgeCV (L2-регуляризация с автоподбором alpha по
кросс-валидации).

Зачем: у коррелирующих признаков (например is_letter_triplet и
is_double_series оба "срабатывают" на ААА/ООО) OLS разбрасывает
коэффициент между ними произвольно и шумно — на выборке 8201/6825
разного размера is_letter_triplet то +510%, то +128% в зависимости
от того, какие ещё признаки есть в модели. Ridge сжимает
коэффициенты коррелирующих признаков сообща и устойчивее к такому
шуму — не нужно вручную решать, какой признак "неправильного
знака" исключить.

НЕ трогает scoring.py и текущие /similar-ols, /evaluate-ols — результат
(models/similarity_weights_ridge.json) читает только новый
scoring_ridge.py (эндпоинты /similar-ridge, /evaluate-ridge).

Запуск (~15-20 минут):
    docker compose run --rm --no-deps similarity python -m app.scripts.train_similarity_weights_ridge
"""

import asyncio
import json
import logging
import math
import random
import time

import httpx

from app.scripts.derive_similarity_weights import (
    fetch_autonomera_broad,
    fetch_autonomera_targeted_digits,
    fetch_autonomera_targeted_letters,
    fetch_specnomer_broad,
    fetch_specnomer_letter_masks,
    fetch_specnomer_targeted,
    parse_price,
    random_digit_masks,
    random_letter_masks,
)

from app.similarity.features import extract_full_features
from app.similarity.scoring_ridge import PAIR_FEATURE_NAMES, WEIGHTS_PATH, pair_features

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)

logger = logging.getLogger(__name__)

MAX_PAIRS = 200_000


def collect_records(raw_listings: list) -> list:

    records = []
    seen = set()

    for item in raw_listings:

        price = parse_price(item.get("price"))

        if price is None or price <= 0:
            continue

        features = extract_full_features(item.get("number"))

        if not features:
            continue

        key = (features["number"], price)

        if key in seen:
            continue

        seen.add(key)

        features["price"] = price

        records.append(features)

    return records


def build_pairs(records: list) -> tuple[list, list]:

    n = len(records)
    all_pairs_count = n * (n - 1) // 2

    logger.info("Записей: %s -> возможных пар: %s", n, all_pairs_count)

    if all_pairs_count <= MAX_PAIRS:
        index_pairs = [(i, j) for i in range(n) for j in range(i + 1, n)]
    else:
        index_pairs = set()
        while len(index_pairs) < MAX_PAIRS:
            i = random.randrange(n)
            j = random.randrange(n)
            if i != j:
                index_pairs.add((min(i, j), max(i, j)))
        index_pairs = list(index_pairs)

    rows, targets = [], []

    for i, j in index_pairs:

        a, b = records[i], records[j]

        feats = pair_features(a, b)

        rows.append([feats[name] for name in PAIR_FEATURE_NAMES])
        targets.append(abs(math.log(a["price"]) - math.log(b["price"])))

    logger.info("Пар в анализе: %s", len(rows))

    return rows, targets


async def collect_raw_listings() -> list:

    async with httpx.AsyncClient(timeout=60) as client:

        digit_masks = list(
            dict.fromkeys(
                [
                    "777", "888", "999", "555", "111", "222", "333", "444", "666",
                    "100", "200", "300", "400", "500", "600", "700", "800", "900",
                    "001", "002", "003", "004", "005", "006", "007", "008", "009",
                ]
                + random_digit_masks(6)
            )
        )

        letter_series_masks = random_letter_masks(10)

        specnomer_digit_masks = [f"*{d}**" for d in digit_masks]
        specnomer_letter_masks = [
            f"{m[0]}***{m[1]}{m[2]}" for m in letter_series_masks
        ]

        logger.info("Собираю широкую выборку...")

        broad_specnomer = await fetch_specnomer_broad(client, pages=20)
        broad_autonomera = await fetch_autonomera_broad(client)

        logger.info("Собираю прицельную выборку по цифрам (%s масок)...", len(digit_masks))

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

    return (
        broad_specnomer
        + broad_autonomera
        + targeted_specnomer_digits
        + targeted_autonomera_digits
        + targeted_specnomer_letters
        + targeted_autonomera_letters
    )


def train(rows: list, targets: list) -> dict:

    from sklearn.linear_model import RidgeCV

    model = RidgeCV(alphas=[0.01, 0.1, 1.0, 10.0, 100.0], cv=5)
    model.fit(rows, targets)

    # np.float64 не сериализуется json.dump — приводим к float сразу.
    r2 = float(model.score(rows, targets))
    alpha = float(model.alpha_)

    coefs = {name: float(b) for name, b in zip(PAIR_FEATURE_NAMES, model.coef_)}

    print()
    print("=" * 60)
    print(f"RidgeCV: alpha={alpha}, R^2={r2:.4f}")
    print("=" * 60)

    for name, b in sorted(coefs.items(), key=lambda kv: kv[1]):
        print(f"  {name}: {b:+.4f}")

    raw_weights = {name: max(-b, 0) for name, b in coefs.items()}
    total = sum(raw_weights.values())

    normalized = (
        {name: round(100 * v / total, 2) for name, v in raw_weights.items()}
        if total > 0
        else {}
    )

    print()
    print("Нормированные веса (0..100):")
    for name, v in sorted(normalized.items(), key=lambda kv: -kv[1]):
        if v > 0:
            print(f"  {name}: {v}")
    print("=" * 60)

    return {
        "weights": normalized,
        "r2": r2,
        "alpha": alpha,
    }


async def main():

    started = time.monotonic()

    raw_listings = await collect_raw_listings()

    records = collect_records(raw_listings)

    logger.info(
        "Валидных записей (номер+цена, без дублей): %s из %s сырых",
        len(records),
        len(raw_listings),
    )

    if len(records) < 30:
        logger.error("Слишком мало данных (%s записей).", len(records))
        return

    rows, targets = build_pairs(records)

    result = train(rows, targets)

    result["n_records"] = len(records)
    result["trained_at"] = time.time()

    WEIGHTS_PATH.parent.mkdir(parents=True, exist_ok=True)

    with open(WEIGHTS_PATH, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)

    logger.info("Веса сохранены: %s", WEIGHTS_PATH)
    logger.info("Готово за %.1f сек.", time.monotonic() - started)


if __name__ == "__main__":
    asyncio.run(main())
