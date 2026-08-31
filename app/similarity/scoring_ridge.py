import json
import logging
import os
from pathlib import Path

from app.similarity.features import extract_full_features

logger = logging.getLogger(__name__)

# Тот же volume, что и у price_model.py — см. docker-compose.yml.
WEIGHTS_PATH = Path(
    os.getenv("SIMILARITY_RIDGE_WEIGHTS_PATH", "/app/models/similarity_weights_ridge.json")
)

# Порог для /similar-ridge и /evaluate-ridge. Веса нормированы к той
# же шкале 0..100, что и в scoring.py, поэтому дефолт стартует с тем
# же числом — но шкала не идентична (сумма весов ridge может быть
# распределена по-другому), возможно потребует подстройки после
# первого реального обучения.
DEFAULT_THRESHOLD = float(os.getenv("SIMILARITY_RIDGE_DEFAULT_THRESHOLD", "20"))

# Те же 15 признаков совпадения, что в analyze_price_patterns.py
# (блок B) — без both_named_combo: гипотеза проверена отдельно и
# дала маргинальный вклад (нормированный вес 3 из 100 при OLS),
# осознанно не включаем её в продовую модель весов.
PAIR_FEATURE_NAMES = [
    "digit1_match",
    "digit2_match",
    "digit3_match",
    "series1_match",
    "series2_match",
    "letter1_match",
    "region_match",
    "region_len_match",
    "region_group_match",
    "both_repeating",
    "both_round_hundred",
    "both_low_number",
    "both_palindrome",
    "both_letter_triplet",
    "both_double_series",
]


def extract_features(number: str) -> dict | None:
    return extract_full_features(number)


def pair_features(a: dict, b: dict) -> dict:

    return {
        "digit1_match": int(a["digit1"] == b["digit1"]),
        "digit2_match": int(a["digit2"] == b["digit2"]),
        "digit3_match": int(a["digit3"] == b["digit3"]),
        "series1_match": int(a["series1"] == b["series1"]),
        "series2_match": int(a["series2"] == b["series2"]),
        "letter1_match": int(a["letter1"] == b["letter1"]),
        "region_match": int(a["region"] == b["region"]),
        "region_len_match": int(a["region_len2"] == b["region_len2"]),
        "region_group_match": int(
            a["region_group"] is not None and a["region_group"] == b["region_group"]
        ),
        "both_repeating": int(a["is_repeating"] and b["is_repeating"]),
        "both_round_hundred": int(a["is_round_hundred"] and b["is_round_hundred"]),
        "both_low_number": int(a["is_low_number"] and b["is_low_number"]),
        "both_palindrome": int(a["is_palindrome"] and b["is_palindrome"]),
        "both_letter_triplet": int(a["is_letter_triplet"] and b["is_letter_triplet"]),
        "both_double_series": int(a["is_double_series"] and b["is_double_series"]),
    }


_weights_bundle = None


def _load_weights():
    global _weights_bundle

    if _weights_bundle is not None:
        return _weights_bundle

    if not WEIGHTS_PATH.exists():
        logger.warning(
            "Ridge similarity weights not found at %s — /similar-ridge "
            "and /evaluate-ridge will 503",
            WEIGHTS_PATH,
        )
        return None

    with open(WEIGHTS_PATH, encoding="utf-8") as f:
        _weights_bundle = json.load(f)

    return _weights_bundle


def similarity_score(source: dict, candidate: dict) -> int | None:
    """
    None означает "веса ещё не обучены" — вызывающий код должен
    вернуть понятную ошибку, а не 0-й скор молча.
    """

    bundle = _load_weights()

    if bundle is None:
        return None

    weights = bundle.get("weights", {})

    feats = pair_features(source, candidate)

    score = sum(weights.get(name, 0) * value for name, value in feats.items())

    return round(score)
