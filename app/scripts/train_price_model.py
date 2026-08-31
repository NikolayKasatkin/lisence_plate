"""
Подход А ("другая модель для прогноза цены"): вместо аддитивных
эмпирических весов (scoring.py) — градиентный бустинг
(HistGradientBoostingRegressor) прямо на сырых признаках номера
(буквы/цифры как категории + структурные флаги). В отличие от
analyze_price_patterns.py, не требует вручную придумывать и
проверять каждый паттерн (777, АМР, ...) — модель сама находит
взаимодействия категориальных признаков.

НЕ трогает существующие /similar-ols, /evaluate-ols,
/evaluate-dual-median — результат обучения (models/price_model.joblib)
читает только новый эндпоинт POST /predict-price-boosting.

Запуск (~15-20 минут, столько же, сколько сбор данных для
analyze_price_patterns.py):
    docker compose run --rm --no-deps similarity python -m app.scripts.train_price_model
"""

import asyncio
import logging
import math
import time

import httpx

from app.plate_ai.parser import RUSSIAN_LETTERS
from app.pricing.region_groups import REGION_GROUPS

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
from app.similarity.price_model import (
    CATEGORICAL_COLUMNS,
    FEATURE_COLUMNS,
    MODEL_PATH,
    build_feature_row,
    categorical_mask,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)

logger = logging.getLogger(__name__)


def build_vocabs() -> dict:
    return {
        "letter1": list(RUSSIAN_LETTERS),
        "digit1": [str(i) for i in range(10)],
        "digit2": [str(i) for i in range(10)],
        "digit3": [str(i) for i in range(10)],
        "series1": list(RUSSIAN_LETTERS),
        "series2": list(RUSSIAN_LETTERS),
        "region_group": list(REGION_GROUPS.keys()),
    }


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

        letter_series_masks = random_letter_masks(15)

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


def train(records: list) -> dict:

    from sklearn.ensemble import HistGradientBoostingRegressor
    from sklearn.metrics import r2_score
    from sklearn.model_selection import train_test_split

    import numpy as np

    vocabs = build_vocabs()

    # HistGradientBoostingRegressor с categorical_features читает
    # X.shape напрямую (до внутренней конвертации) — plain list
    # ломается на AttributeError, нужен numpy-массив.
    X = np.array([build_feature_row(r, vocabs) for r in records], dtype=float)
    y = np.array([math.log(r["price"]) for r in records], dtype=float)

    X_train, X_test, y_train, y_test = train_test_split(
        X, y, test_size=0.2, random_state=42
    )

    model = HistGradientBoostingRegressor(
        categorical_features=categorical_mask(),
        random_state=42,
        max_iter=300,
        learning_rate=0.05,
    )

    model.fit(X_train, y_train)

    # np.float64 не сериализуется в JSON-ответе /predict-price-boosting
    # (FastAPI) — приводим к float сразу.
    r2_train = float(r2_score(y_train, model.predict(X_train)))
    r2_test = float(r2_score(y_test, model.predict(X_test)))

    logger.info("R^2 train: %.4f", r2_train)
    logger.info("R^2 test:  %.4f", r2_test)

    return {
        "model": model,
        "vocabs": vocabs,
        "feature_columns": FEATURE_COLUMNS,
        "categorical_columns": CATEGORICAL_COLUMNS,
        "n_samples": len(records),
        "r2_train": r2_train,
        "r2_test": r2_test,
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

    if len(records) < 200:
        logger.error(
            "Слишком мало данных (%s записей) для обучения бустинга.",
            len(records),
        )
        return

    bundle = train(records)

    import joblib

    MODEL_PATH.parent.mkdir(parents=True, exist_ok=True)
    joblib.dump(bundle, MODEL_PATH)

    logger.info("Модель сохранена: %s", MODEL_PATH)
    logger.info("Готово за %.1f сек.", time.monotonic() - started)


if __name__ == "__main__":
    asyncio.run(main())
