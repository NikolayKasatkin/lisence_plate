"""
Сравнивает 4 методологии оценки цены similarity-сервиса на одной и
той же свежей выборке реальных объявлений — какая из них точнее
предсказывает РЕАЛЬНУЮ цену конкретного объявления:

  - evaluate-dual-median — старая боевая методология
    (app/pricing/aggregator.py): взвешенное (по count) среднее
    digit.median/letter.median.
  - evaluate-ols — поиск похожих + веса OLS (app/similarity/scoring.py):
    market_price (взвешенная медиана похожих).
  - evaluate-ridge — то же самое, веса Ridge
    (app/similarity/scoring_ridge.py).
  - predict-price-boosting — прямой прогноз градиентным бустингом
    (app/similarity/price_model.py), без поиска похожих вообще.
  - predict-price-ensemble — взвешенное среднее всех четырёх выше
    (app/similarity/ensemble.py), веса обратны их MdAPE из
    ПРЕДЫДУЩЕГО запуска этого же скрипта (см. константы WEIGHT_*
    там) — при каждом новом прогоне стоит свериться, не изменился
    ли порядок точности методологий, и при необходимости обновить
    веса.

Логика вызывается напрямую (не по HTTP) — тот же код, что стоит за
эндпоинтами similarity-сервиса, просто без сетевого раунд-трипа.
ensemble_estimate() сам внутри считает все 4 отдельные оценки, так
что этот скрипт вызывает его один раз на номер, а не дублирует
запросы отдельными вызовами estimate_*.

Метрики (в лог-пространстве, устойчивее к тому, что цены на номера
различаются на 2-3 порядка):
  - MdAPE — медианная абсолютная % ошибка |pred-actual|/actual.
  - MdALE — медианная абсолютная ошибка |log(pred)-log(actual)|.
  - coverage — на скольких % тестовых номеров методология вообще
    дала оценку (не null из-за нехватки данных/необученной модели).

ВАЖНО: тестовая выборка — свежий снимок специалистов с тех же самых
сайтов (specnomer/autonomera777), на которых в целом обучались и
веса OLS/Ridge, и модель бустинга — это НЕ строго "held-out" тест в
академическом смысле (конкретное тестовое объявление МОГЛО попасть
в обучающую выборку бустинга, если оно всё ещё висит на сайте).
Тем не менее ни одна из методологий не может "запомнить" ответ по
номеру напрямую (OLS/Ridge вообще не видят number, только признаки
совпадения; бустинг предсказывает по категориальным признакам
номера, не по цене конкретного объявления) — поэтому сравнение
результатов друг с другом всё равно показательно, просто не стоит
воспринимать r2/MdAPE как строгую generalization-оценку в отрыве от
контекста.

Запуск (~10-25 минут, зависит от N_TEST_NUMBERS и того, сколько
номеров попадут под "семейный поиск"):
    docker compose up -d postgres autonomera777 similarity
    docker compose run --rm --no-deps similarity \
        python -m app.scripts.backtest_methodologies
    docker compose down
"""

import asyncio
import logging
import math
import random
import time

import httpx

from app.scripts.derive_similarity_weights import (
    fetch_autonomera_broad,
    fetch_autonomera_targeted_digits,
    fetch_specnomer_broad,
    fetch_specnomer_targeted,
    parse_price,
)

from app.similarity.ensemble import ensemble_estimate
from app.similarity.features import extract_full_features

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)

logger = logging.getLogger(__name__)

N_TEST_NUMBERS = 30

# Немного прицельных спецпаттернов — иначе широкая выборка (browse-new)
# почти целиком состоит из "обычных" номеров, а нас интересует и
# точность на спецпаттернах (777, ААА, ...), где методологии
# расходятся сильнее всего (см. docs/similarity-patterns.md).
TARGETED_DIGIT_MASKS = ["777", "111", "555", "100", "001", "222"]

METHODOLOGIES = [
    "dual_median",
    "ols",
    "ridge",
    "boosting",
    "ensemble",
]


def stratified_sample(records: list[dict], n: int) -> list[dict]:
    """
    Без этого случайная выборка почти целиком состояла бы из
    "обычных" номеров (спецпаттерны — единицы процентов рынка) —
    берём по несколько штук из каждой паттерн-группы + остаток
    "обычных", чтобы тест реально сравнивал методологии и на
    спецпаттернах, а не только на рядовых номерах.
    """

    buckets: dict[str, list[dict]] = {
        "repeating": [],
        "round_hundred": [],
        "low_number": [],
        "letter_triplet": [],
        "ordinary": [],
    }

    for r in records:

        if r["is_repeating"]:
            buckets["repeating"].append(r)
        elif r["is_round_hundred"]:
            buckets["round_hundred"].append(r)
        elif r["is_low_number"]:
            buckets["low_number"].append(r)
        elif r["is_letter_triplet"]:
            buckets["letter_triplet"].append(r)
        else:
            buckets["ordinary"].append(r)

    per_special = max(1, n // 8)

    picked: list[dict] = []
    picked_numbers = set()

    for key in ("repeating", "round_hundred", "low_number", "letter_triplet"):

        pool = buckets[key]
        random.shuffle(pool)

        for r in pool[:per_special]:

            if r["number"] not in picked_numbers:
                picked.append(r)
                picked_numbers.add(r["number"])

    ordinary = buckets["ordinary"]
    random.shuffle(ordinary)

    for r in ordinary:

        if len(picked) >= n:
            break

        if r["number"] not in picked_numbers:
            picked.append(r)
            picked_numbers.add(r["number"])

    random.shuffle(picked)

    return picked[:n]


async def collect_test_set(n: int) -> list[tuple[str, int]]:

    async with httpx.AsyncClient(timeout=60) as client:

        broad_specnomer = await fetch_specnomer_broad(client, pages=10)
        broad_autonomera = await fetch_autonomera_broad(client)

        specnomer_masks = [f"*{d}**" for d in TARGETED_DIGIT_MASKS]

        targeted_specnomer = await fetch_specnomer_targeted(client, specnomer_masks)
        targeted_autonomera = await fetch_autonomera_targeted_digits(
            client, TARGETED_DIGIT_MASKS
        )

    all_raw = (
        broad_specnomer + broad_autonomera + targeted_specnomer + targeted_autonomera
    )

    records = []
    seen = set()

    for item in all_raw:

        price = parse_price(item.get("price"))

        if price is None or price <= 0:
            continue

        features = extract_full_features(item.get("number"))

        if not features:
            continue

        if features["number"] in seen:
            continue

        seen.add(features["number"])

        features["price"] = price

        records.append(features)

    logger.info("Кандидатов в тестовую выборку: %s из %s сырых", len(records), len(all_raw))

    sample = stratified_sample(records, n)

    return [(r["number"], r["price"]) for r in sample]


async def evaluate_number(number: str, actual_price: int) -> dict:
    """
    Один вызов ensemble_estimate() уже считает все 4 отдельные
    оценки внутри себя (app/similarity/ensemble.py) — незачем
    дублировать те же сетевые запросы отдельными вызовами
    estimate_ols/estimate_ridge/... вдобавок к нему.
    """

    result = await ensemble_estimate(number)

    return {
        "number": number,
        "actual": actual_price,
        "dual_median": result["estimates"]["dual_median"],
        "ols": result["estimates"]["ols"],
        "ridge": result["estimates"]["ridge"],
        "boosting": result["estimates"]["boosting"],
        "ensemble": result["ensemble_price"],
    }


def report(results: list[dict]):

    print()
    print("=" * 90)
    print(
        f"{'номер':<14}{'реальная':>12}{'dual_median':>14}{'ols':>12}"
        f"{'ridge':>12}{'boosting':>12}{'ensemble':>13}"
    )
    print("=" * 90)

    for r in results:

        def fmt(v):
            return f"{v:,.0f}".replace(",", " ") if v is not None else "—"

        print(
            f"{r['number']:<14}{fmt(r['actual']):>12}{fmt(r['dual_median']):>14}"
            f"{fmt(r['ols']):>12}{fmt(r['ridge']):>12}{fmt(r['boosting']):>12}"
            f"{fmt(r['ensemble']):>13}"
        )

    print("=" * 90)
    print()

    print(f"{'методология':<14}{'coverage':>10}{'MdAPE':>10}{'MdALE':>10}")
    print("-" * 44)

    for name in METHODOLOGIES:

        pairs = [
            (r[name], r["actual"])
            for r in results
            if r[name] is not None and r["actual"] > 0
        ]

        coverage = 100 * len(pairs) / len(results) if results else 0

        if not pairs:
            print(f"{name:<14}{coverage:>9.0f}%{'—':>10}{'—':>10}")
            continue

        ape = sorted(
            abs(pred - actual) / actual
            for pred, actual in pairs
        )
        ale = sorted(
            abs(math.log(pred) - math.log(actual))
            for pred, actual in pairs
            if pred > 0
        )

        def median_of(xs):
            n = len(xs)
            mid = n // 2
            return xs[mid] if n % 2 else (xs[mid - 1] + xs[mid]) / 2

        mdape = median_of(ape) * 100
        mdale = median_of(ale) if ale else float("nan")

        print(f"{name:<14}{coverage:>9.0f}%{mdape:>9.1f}%{mdale:>10.3f}")

    print("-" * 44)
    print(
        "MdAPE — медианная абсолютная % ошибка. MdALE — медианная "
        "абсолютная ошибка в лог-цене (устойчивее к разбросу цен на "
        "порядки). Меньше — лучше по обеим."
    )


async def main():

    started = time.monotonic()

    test_set = await collect_test_set(N_TEST_NUMBERS)

    logger.info("Тестовых номеров: %s", len(test_set))

    if len(test_set) < 5:
        logger.error("Слишком мало тестовых номеров.")
        return

    results = []

    for i, (number, price) in enumerate(test_set, 1):

        logger.info("[%s/%s] %s (реальная цена %s)", i, len(test_set), number, price)

        result = await evaluate_number(number, price)

        results.append(result)

    report(results)

    logger.info("Готово за %.1f сек.", time.monotonic() - started)


if __name__ == "__main__":
    asyncio.run(main())
