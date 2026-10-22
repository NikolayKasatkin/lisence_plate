import asyncio
import logging
from statistics import median

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

from app.pricing.aggregator import aggregator
from app.valuation.undervalued_detector import is_undervalued

from app.similarity import scoring_ridge
from app.similarity.ensemble import ensemble_estimate
from app.similarity.price_model import predict_price
from app.similarity.price_model_v2 import predict_price as predict_price_v2
from app.similarity.price_model_reference import (
    predict_reference_price,
)
from app.similarity.scoring import (
    DEFAULT_LIMIT,
    DEFAULT_THRESHOLD,
    MIN_SAMPLE_SIZE,
    RANGE_HIGH_PERCENTILE,
    RANGE_LOW_PERCENTILE,
    weighted_percentile_rank,
    weighted_quantile,
)
from app.similarity.search import find_similar, find_similar_ridge

logging.basicConfig(level=logging.INFO)

logger = logging.getLogger(__name__)

app = FastAPI(
    title="Similarity Service",
    version="1.0.0",
)


class SimilarRequest(BaseModel):
    number: str
    threshold: float = DEFAULT_THRESHOLD
    limit: int = DEFAULT_LIMIT


class EvaluateRequest(BaseModel):
    number: str
    price: int
    threshold: float = DEFAULT_THRESHOLD
    min_sample_size: int = MIN_SAMPLE_SIZE
    range_low_percentile: float = RANGE_LOW_PERCENTILE
    range_high_percentile: float = RANGE_HIGH_PERCENTILE


class EvaluateDualMedianRequest(BaseModel):
    number: str
    price: int


class PredictPriceRequest(BaseModel):
    number: str


class EvaluateRidgeRequest(BaseModel):
    number: str
    price: int
    threshold: float = scoring_ridge.DEFAULT_THRESHOLD
    min_sample_size: int = MIN_SAMPLE_SIZE
    range_low_percentile: float = RANGE_LOW_PERCENTILE
    range_high_percentile: float = RANGE_HIGH_PERCENTILE


class PredictPriceEnsembleRequest(BaseModel):
    number: str


@app.get("/health")
async def health():
    return {"status": "ok"}


def market_stats(
    priced: list[tuple[int, float]],
    reference_price,
    min_sample_size: int,
    range_low_percentile: float,
    range_high_percentile: float,
) -> dict:
    """
    Общий блок метрик для /evaluate-ols, /evaluate-ridge и
    /predict-price-boosting — считается один раз, вызывающий код
    только передаёт свой список (price, score) похожих и цену,
    относительно которой нужен percentile (введённая пользователем
    в /evaluate-*, спрогнозированная моделью в /predict-price-boosting).

    market_price/median/min/max/market_range_low/high НЕ зависят от
    reference_price вообще — это чистая рыночная статистика по
    похожим объявлениям, reference_price используется только для
    percentile.
    """

    count = len(priced)

    if count < min_sample_size:
        return {
            "count": count,
            "sufficient_data": False,
            "percentile": None,
            "market_price": None,
            "median": None,
            "min": None,
            "max": None,
            "market_range_low": None,
            "market_range_high": None,
        }

    prices = sorted(p for p, _ in priced)

    return {
        "count": count,
        "sufficient_data": True,
        "percentile": weighted_percentile_rank(reference_price, priced),
        "market_price": weighted_quantile(priced, 50),
        "median": round(median(prices)),
        "min": prices[0],
        "max": prices[-1],
        "market_range_low": weighted_quantile(priced, range_low_percentile),
        "market_range_high": weighted_quantile(priced, range_high_percentile),
    }


@app.post("/similar-ols")
async def similar_ols(request: SimilarRequest):
    """
    Вход: номер. Выход: список номеров с оценкой похожести
    (0-100) на исходный, отсортированный по убыванию score.

    Веса (см. app/similarity/scoring.py) выведены эмпирически
    из реальных данных Specnomer/Autonomera777, а не подобраны
    на глаз.
    """

    source, candidates = await find_similar(request.number, request.threshold)

    ranked = sorted(
        candidates,
        key=lambda x: -x["score"],
    )[: request.limit]

    return {
        "number": source["number"],
        "count": len(ranked),
        "similar": ranked,
    }


@app.post("/evaluate-ols")
async def evaluate_ols(request: EvaluateRequest):
    """
    Вход: номер + цена (например цена из объявления/поста).
    Выход: рыночная цена (market_price), рыночный диапазон
    (market_range_low/high) и перцентиль запрошенной цены среди
    похожих объявлений (чем выше — тем дешевле относительно
    рынка).

    market_price/диапазон/перцентиль ВЗВЕШЕНЫ по similarity
    score: чем похожее объявление на исходный номер, тем сильнее
    его цена двигает итоговые метрики — а не "один голос на
    объявление", как в обычной медиане. См. docs/similarity-patterns.md.

    market_price — взвешенная МЕДИАНА (50-й взвешенный перцентиль),
    не среднее: среднее исказил бы единичный выброс (в выборке
    реально встречаются и шуточные объявления по несколько рублей,
    и в разы завышенные цены) — медиана устойчива к ним.

    min/max — необработанные крайние значения выборки (могут
    быть искажены опечатками/шуточными объявлениями), median —
    тоже невзвешенный, для сравнения с взвешенными метриками.

    Если похожих объявлений с ценой меньше min_sample_size —
    сигнал не используется (все метрики = null,
    sufficient_data = false), а не считается на маленькой,
    ненадёжной выборке.
    """

    source, candidates = await find_similar(request.number, request.threshold)

    priced = [
        (c["price"], c["score"])
        for c in candidates
        if c["price"] is not None
    ]

    stats = market_stats(
        priced,
        request.price,
        request.min_sample_size,
        request.range_low_percentile,
        request.range_high_percentile,
    )

    return {
        "number": source["number"],
        "price": request.price,
        **stats,
    }


def _stats_block(stats: dict | None, price: int, mask_key: str) -> dict | None:
    """
    stats: результат aggregator.get_digit_statistics/
    get_letter_statistics (см. app/pricing/aggregator.py) —
    среди прочего содержит "prices": отсортированный список цен
    похожих объявлений, использованных для медианы.
    """

    if not stats:
        return None

    prices = stats.get("prices") or []

    percentile = (
        weighted_percentile_rank(
            price,
            [(p, 1) for p in prices],
        )
        if prices
        else None
    )

    return {
        "mask": stats[mask_key],
        "count": stats["count"],
        "median": stats["median"],
        "min": stats["min"],
        "max": stats["max"],
        "percentile": percentile,
    }


@app.post("/evaluate-dual-median")
async def evaluate_dual_median(request: EvaluateDualMedianRequest):
    """
    Текущая боевая методология (app/pricing/aggregator.py +
    app/valuation/undervalued_detector.py), вынесенная сюда как
    API — чтобы все методологии оценки жили в одном сервисе.
    Рабочий бот пока продолжает считать это внутри себя напрямую,
    этот эндпоинт для сравнения/будущего переключения.

    Две ОТДЕЛЬНЫЕ медианы — по маске цифр (*DDD**, любые буквы)
    и по маске букв (L***SS, любые цифры), с жёстким фильтром по
    региону (группа + длина кода). В отличие от /evaluate-ols — без
    взвешивания по похожести, каждое объявление внутри своей
    маски учитывается поровну. Percentile для каждой медианы
    добавлен новый (в боевом коде его не было — только медиана/
    мин/макс и отношение к медиане).
    """

    number = request.number.upper().strip()

    digit_stats, letter_stats = await asyncio.gather(
        aggregator.get_digit_statistics(number),
        aggregator.get_letter_statistics(number),
    )

    is_good, valuation = is_undervalued(
        request.price,
        digit_stats,
        letter_stats,
    )

    return {
        "number": number,
        "price": request.price,
        "digit": _stats_block(digit_stats, request.price, "digits"),
        "letter": _stats_block(letter_stats, request.price, "letters"),
        "is_undervalued": is_good if (digit_stats or letter_stats) else None,
        "valuation": valuation,
    }


# =================================================================
# Подход А: прямой прогноз цены градиентным бустингом
# (app/scripts/train_price_model.py) — модель сама выучила эффект
# паттернов на сырых признаках номера, без ручных весов и без
# поиска похожих объявлений вообще. Веса/поиск похожих
# (/similar-ols, /evaluate-ols) не затронуты.
# =================================================================


@app.post("/predict-price-boosting")
async def predict_price_boosting(request: PredictPriceRequest):
    """
    Вход: номер. Выход: только прогноз цены обученной моделью
    (HistGradientBoostingRegressor на log(price)) — number,
    predicted_price, trained_on_samples, r2_test. Никакого поиска
    похожих объявлений/рыночных метрик здесь нет (это делают
    /evaluate-ols, /evaluate-ridge, /evaluate-dual-median) — чистый
    прогноз модели, ничего больше.

    503, если модель ещё не обучена (нет models/price_model.joblib —
    см. app/scripts/train_price_model.py) или номер некорректен.
    """

    result = predict_price(request.number)

    if result is None:
        raise HTTPException(
            status_code=503,
            detail=(
                "Модель прогноза цены не обучена или номер некорректен "
                "(запустите app.scripts.train_price_model)"
            ),
        )

    return result


@app.post("/predict-price-boosting-v2")
async def predict_price_boosting_v2(request: PredictPriceRequest):
    """
    То же самое, что /predict-price-boosting, но модель v2
    (app/scripts/train_price_model_v2.py): регуляризация
    (min_samples_leaf, l2_regularization) против переобучения на
    редких разреженных комбинациях + сырой регион как отдельная
    категория (v1 видел только region_group/region_len2). v1 не
    затронут — оба эндпоинта работают параллельно для сравнения.

    503, если модель ещё не обучена (нет
    models/price_model_v2.joblib — см.
    app/scripts/train_price_model_v2.py) или номер некорректен.
    """

    result = predict_price_v2(request.number)

    if result is None:
        raise HTTPException(
            status_code=503,
            detail=(
                "Модель прогноза цены v2 не обучена или номер некорректен "
                "(запустите app.scripts.train_price_model_v2)"
            ),
        )

    return result


@app.post("/predict-price-reference")
async def predict_price_reference(request: PredictPriceRequest):
    """
    Внутренний, не для прод-потока: прогноз по CatBoost, обученному
    на вручную проставленных реперных ценах (см. data/exports/ и
    app/scripts/train_reference_catboost.py), а НЕ на спарсенных
    ценах с сайтов, как /predict-price-boosting(-v2). Модель и
    датасет только локальные — models/catboost_reference_model.cbm
    на прод не выкладывается, порт сервиса не публикуется.

    503, если модели нет на диске или номер/регион не поддержан
    (только 13 кодов Москвы/области — см.
    app/similarity/price_model_reference.py).
    """

    result = predict_reference_price(request.number)

    if result is None:
        raise HTTPException(
            status_code=503,
            detail=(
                "Референсная модель не обучена, либо номер/регион "
                "не поддержан (запустите "
                "app.scripts.train_reference_catboost)"
            ),
        )

    return result


# =================================================================
# Подход Б: та же механика /similar-ols и /evaluate-ols, но веса
# similarity_score выведены Ridge-регрессией вместо OLS
# (app/scripts/train_similarity_weights_ridge.py) — устойчивее к
# коррелирующим признакам. scoring.py и /similar-ols, /evaluate-ols
# не затронуты.
# =================================================================


@app.post("/similar-ridge")
async def similar_ridge(request: SimilarRequest):
    """
    То же самое, что /similar-ols, но score считается по весам из
    app/scripts/train_similarity_weights_ridge.py (Ridge вместо OLS).
    """

    source, candidates = await find_similar_ridge(request.number, request.threshold)

    ranked = sorted(candidates, key=lambda x: -x["score"])[: request.limit]

    return {
        "number": source["number"],
        "count": len(ranked),
        "similar": ranked,
    }


@app.post("/evaluate-ridge")
async def evaluate_ridge(request: EvaluateRidgeRequest):
    """
    То же самое, что /evaluate-ols, но score считается по весам из
    app/scripts/train_similarity_weights_ridge.py (Ridge вместо OLS).
    """

    source, candidates = await find_similar_ridge(request.number, request.threshold)

    priced = [
        (c["price"], c["score"])
        for c in candidates
        if c["price"] is not None
    ]

    stats = market_stats(
        priced,
        request.price,
        request.min_sample_size,
        request.range_low_percentile,
        request.range_high_percentile,
    )

    return {
        "number": source["number"],
        "price": request.price,
        **stats,
    }


# =================================================================
# Ансамбль: взвешенное среднее всех 4 методологий
# (app/similarity/ensemble.py) — веса обратны их MdAPE на бэктесте
# (app/scripts/backtest_methodologies.py). Ни одна из отдельных
# методологий не меняется, этот эндпоинт их только комбинирует.
# =================================================================


@app.post("/predict-price-ensemble")
async def predict_price_ensemble(request: PredictPriceEnsembleRequest):
    """
    Вход: номер. Выход: ensemble_price — взвешенное среднее оценок
    dual-median, OLS, Ridge и boosting (веса обратны их MdAPE на
    бэктесте, см. app/similarity/ensemble.py), плюс разбивка
    estimates (что дала каждая методология) и weights_used
    (фактические веса ПОСЛЕ нормировки — если какая-то методология
    не дала оценку, она исключена и веса остальных пересчитаны).

    sufficient_data=false (ensemble_price = null), если НИ ОДНА
    методология не дала оценку (номер некорректен, либо совсем нет
    похожих объявлений и модель бустинга не обучена).
    """

    number = request.number.upper().strip()

    result = await ensemble_estimate(number)

    return {
        "number": number,
        **result,
    }
