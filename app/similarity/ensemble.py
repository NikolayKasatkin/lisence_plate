import asyncio
import logging
import os

from fastapi import HTTPException

from app.pricing.aggregator import aggregator

from app.similarity import scoring, scoring_ridge
from app.similarity.price_model import predict_price
from app.similarity.search import find_similar, find_similar_ridge

logger = logging.getLogger(__name__)

# Веса — 1/MdAPE каждой методологии на бэктесте
# (app/scripts/backtest_methodologies.py, 30 реальных объявлений,
# 2026-08-31): чем точнее методология исторически, тем сильнее её
# оценка тянет итог на себя. Нормируются к сумме ПРИ КАЖДОМ запросе
# (см. _combine), а не один раз тут — если какая-то методология не
# дала оценку (мало похожих объявлений / модель не обучена), её
# просто выкидывают, а веса оставшихся честно пересчитываются.
#
#   dual_median  MdAPE=27.4% -> 1/27.4 = 0.0365
#   ols          MdAPE=23.6% -> 1/23.6 = 0.0424
#   ridge        MdAPE=23.9% -> 1/23.9 = 0.0418
#   boosting     MdAPE=19.6% -> 1/19.6 = 0.0510
WEIGHT_DUAL_MEDIAN = float(os.getenv("ENSEMBLE_WEIGHT_DUAL_MEDIAN", "0.0365"))
WEIGHT_OLS = float(os.getenv("ENSEMBLE_WEIGHT_OLS", "0.0424"))
WEIGHT_RIDGE = float(os.getenv("ENSEMBLE_WEIGHT_RIDGE", "0.0418"))
WEIGHT_BOOSTING = float(os.getenv("ENSEMBLE_WEIGHT_BOOSTING", "0.0510"))


def _dual_median_from_stats(
    digit_stats: dict | None,
    letter_stats: dict | None,
) -> float | None:
    """
    Взвешенное (по count) среднее digit.median/letter.median —
    как в /evaluate-dual-median, только вместо двух отдельных
    медиан отдаёт одну точечную оценку.
    """

    parts = []

    if digit_stats:
        parts.append((digit_stats["median"], digit_stats["count"]))

    if letter_stats:
        parts.append((letter_stats["median"], letter_stats["count"]))

    if not parts:
        return None

    total = sum(c for _, c in parts)

    return sum(m * c for m, c in parts) / total


async def estimate_dual_median(number: str) -> float | None:

    digit_stats, letter_stats = await asyncio.gather(
        aggregator.get_digit_statistics(number),
        aggregator.get_letter_statistics(number),
    )

    return _dual_median_from_stats(digit_stats, letter_stats)


async def estimate_ols(number: str) -> float | None:
    """market_price из /evaluate-ols (взвешенная медиана похожих)."""

    try:
        _, candidates = await find_similar(number, scoring.DEFAULT_THRESHOLD)
    except HTTPException:
        raise
    except Exception:
        logger.exception("ensemble: estimate_ols failed: %s", number)
        return None

    priced = [(c["price"], c["score"]) for c in candidates if c["price"] is not None]

    if len(priced) < scoring.MIN_SAMPLE_SIZE:
        return None

    return scoring.weighted_quantile(priced, 50)


async def estimate_ridge_with_candidates(
    number: str,
) -> tuple[float | None, list[tuple[int, float]]]:
    """
    Возвращает (market_price, priced) — priced нужен и для
    market_price (взвешенная медиана), и чтобы отдельно посчитать
    percentile КОНКРЕТНОЙ цены (см. ensemble_estimate_and_percentile)
    без второго похода за кандидатами.
    """

    try:
        _, candidates = await find_similar_ridge(number, scoring_ridge.DEFAULT_THRESHOLD)
    except HTTPException:
        raise
    except Exception:
        logger.exception("ensemble: estimate_ridge failed: %s", number)
        return None, []

    priced = [(c["price"], c["score"]) for c in candidates if c["price"] is not None]

    if len(priced) < scoring.MIN_SAMPLE_SIZE:
        return None, priced

    return scoring.weighted_quantile(priced, 50), priced


async def estimate_ridge(number: str) -> float | None:
    """market_price из /evaluate-ridge (веса Ridge вместо OLS)."""

    market_price, _ = await estimate_ridge_with_candidates(number)

    return market_price


async def estimate_boosting(number: str) -> float | None:
    """predicted_price из /predict-price-boosting."""

    result = predict_price(number)

    return result["predicted_price"] if result else None


def _combine(
    dual_median: float | None,
    ols: float | None,
    ridge: float | None,
    boosting: float | None,
) -> dict:

    estimates = {
        "dual_median": (dual_median, WEIGHT_DUAL_MEDIAN),
        "ols": (ols, WEIGHT_OLS),
        "ridge": (ridge, WEIGHT_RIDGE),
        "boosting": (boosting, WEIGHT_BOOSTING),
    }

    available = {
        name: (value, weight)
        for name, (value, weight) in estimates.items()
        if value is not None
    }

    if not available:
        return {
            "sufficient_data": False,
            "ensemble_price": None,
            "estimates": {name: value for name, (value, _) in estimates.items()},
            "weights_used": {},
        }

    total_weight = sum(weight for _, weight in available.values())

    ensemble_price = (
        sum(value * weight for value, weight in available.values()) / total_weight
    )

    weights_used = {
        name: round(weight / total_weight, 4)
        for name, (_, weight) in available.items()
    }

    return {
        "sufficient_data": True,
        "ensemble_price": round(ensemble_price),
        "estimates": {name: value for name, (value, _) in estimates.items()},
        "weights_used": weights_used,
    }


async def ensemble_estimate(number: str) -> dict:
    """
    Взвешенное среднее 4 методологий (dual_median, ols, ridge,
    boosting) — веса обратны их MdAPE на бэктесте (см. константы
    WEIGHT_* выше). Методология, не давшая оценки (мало похожих
    объявлений / модель не обучена), просто исключается из
    усреднения, а не считается нулём — веса оставшихся нормируются
    заново.
    """

    dual_median, ols, ridge, boosting = await asyncio.gather(
        estimate_dual_median(number),
        estimate_ols(number),
        estimate_ridge(number),
        estimate_boosting(number),
    )

    return _combine(dual_median, ols, ridge, boosting)


async def ensemble_estimate_and_percentile(
    number: str,
    price: int,
    digit_stats: dict | None = None,
    letter_stats: dict | None = None,
) -> dict:
    """
    Для боевого бота (app/plate_ai/service.py::build_number_message):
    ensemble_price — как ensemble_estimate(), плюс percentile
    ВВЕДЁННОЙ цены среди тех же ridge-кандидатов, что уже участвуют
    в ridge-компоненте ансамбля — БЕЗ второго похода за кандидатами
    (см. estimate_ridge_with_candidates).

    digit_stats/letter_stats можно передать уже готовыми (если
    вызывающий код их и так считал, как build_number_message) —
    тогда dual_median не делает повторных запросов к aggregator.
    """

    if digit_stats is None and letter_stats is None:
        dual_median_task = estimate_dual_median(number)
    else:
        async def _dual_median_precomputed():
            return _dual_median_from_stats(digit_stats, letter_stats)

        dual_median_task = _dual_median_precomputed()

    dual_median, ols, (ridge, ridge_priced), boosting = await asyncio.gather(
        dual_median_task,
        estimate_ols(number),
        estimate_ridge_with_candidates(number),
        estimate_boosting(number),
    )

    result = _combine(dual_median, ols, ridge, boosting)

    result["percentile"] = (
        scoring.weighted_percentile_rank(price, ridge_priced)
        if ridge_priced
        else None
    )

    return result
