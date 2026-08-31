import logging
import math
import os
from pathlib import Path

from app.similarity.features import extract_full_features

logger = logging.getLogger(__name__)

# Отдельный файл от v1 (models/price_model.joblib) — не трогаем
# уже работающий /predict-price-boosting, v2 живёт рядом как
# самостоятельная модель для сравнения.
MODEL_PATH = Path(os.getenv("PRICE_MODEL_V2_PATH", "/app/models/price_model_v2.joblib"))

NUMERIC_COLUMNS = [
    "region_len2",
    "is_moscow",
    "is_repeating",
    "is_round_hundred",
    "is_low_number",
    "is_palindrome",
    "is_sequential",
    "is_letter_triplet",
    "is_double_series",
]

# v2 отличие от v1: добавлен сырой регион как категория. v1 видел
# только region_group/region_len2 — конкретный код региона (77 vs
# 197 vs 799) внутри одной и той же группы несёт разный "престиж",
# это было невидимо модели. Словарь региона строится динамически из
# обучающей выборки (см. train_price_model_v2.py) — в отличие от
# букв/цифр, множество кодов регионов заранее не фиксировано.
CATEGORICAL_COLUMNS = [
    "letter1",
    "digit1",
    "digit2",
    "digit3",
    "series1",
    "series2",
    "region_group",
    "region",
]

FEATURE_COLUMNS = NUMERIC_COLUMNS + CATEGORICAL_COLUMNS


def _encode_category(value, vocab: list) -> float:
    try:
        return float(vocab.index(value))
    except ValueError:
        # Не встречалось в обучающей выборке — отдельный код "неизвестно".
        return float(len(vocab))


def build_feature_row(features: dict, vocabs: dict) -> list:
    row = [float(features[name]) for name in NUMERIC_COLUMNS]

    for name in CATEGORICAL_COLUMNS:
        row.append(_encode_category(features[name], vocabs[name]))

    return row


def categorical_mask() -> list:
    return [name in CATEGORICAL_COLUMNS for name in FEATURE_COLUMNS]


_model_bundle = None


def _load():
    global _model_bundle

    if _model_bundle is not None:
        return _model_bundle

    if not MODEL_PATH.exists():
        logger.warning(
            "Price model v2 not found at %s — /predict-price-boosting-v2 will 503",
            MODEL_PATH,
        )
        return None

    import joblib

    _model_bundle = joblib.load(MODEL_PATH)

    logger.info(
        "Price model v2 loaded: %s samples, r2_test=%.3f",
        _model_bundle.get("n_samples"),
        _model_bundle.get("r2_test", 0.0),
    )

    return _model_bundle


def predict_price(number: str) -> dict | None:
    """
    Возвращает None если модель не обучена (файла нет) ИЛИ номер
    некорректен.
    """

    bundle = _load()

    if bundle is None:
        return None

    features = extract_full_features(number)

    if not features:
        return None

    import numpy as np

    row = build_feature_row(features, bundle["vocabs"])

    log_price = float(bundle["model"].predict(np.array([row], dtype=float))[0])

    return {
        "number": features["number"],
        "predicted_price": round(math.exp(log_price)),
        "trained_on_samples": bundle.get("n_samples"),
        "r2_test": bundle.get("r2_test"),
    }
