from app.plate_ai.parser import normalize_number
from app.pricing.region_groups import get_region_group

# Полный набор признаков одного номера — суперсет scoring.py::
# extract_features (у которого только то, что реально используется
# в боевом similarity_score). Этот модуль отдельный и НЕ меняет
# scoring.py — используется новыми подходами (price_model.py,
# scoring_ridge.py), чтобы не задевать уже работающие /similar-ols
# и /evaluate-ols.
#
# Набор признаков и их вычисление зеркалит
# app/scripts/analyze_price_patterns.py::extract_number_features
# (там же обоснование каждого признака), но без ограничения
# "только Москва/область" — здесь это просто признаки номера,
# а не обучающая выборка.


def extract_full_features(number: str) -> dict | None:

    normalized = normalize_number(number)

    if not normalized:
        return None

    letter1 = normalized[0]
    digits = normalized[1:4]
    series = normalized[4:6]
    region = normalized[6:]

    d = [int(ch) for ch in digits]

    is_repeating = d[0] == d[1] == d[2]
    is_round_hundred = digits[1] == "0" and digits[2] == "0"
    is_low_number = digits[0] == "0" and digits[1] == "0" and not is_repeating
    is_palindrome = (digits == digits[::-1]) and not is_repeating
    is_sequential = (
        d[1] == d[0] + 1 and d[2] == d[1] + 1
    ) or (
        d[1] == d[0] - 1 and d[2] == d[1] - 1
    )
    is_letter_triplet = letter1 == series[0] == series[1]
    is_double_series = series[0] == series[1]

    region_group = get_region_group(normalized)

    return {
        "number": normalized,
        "letter1": letter1,
        "digits": digits,
        "digit1": digits[0],
        "digit2": digits[1],
        "digit3": digits[2],
        "series": series,
        "series1": series[0],
        "series2": series[1],
        "region": region,
        "region_len2": len(region) == 2,
        "region_group": region_group,
        "is_moscow": region_group == "moscow",
        "is_repeating": is_repeating,
        "is_round_hundred": is_round_hundred,
        "is_low_number": is_low_number,
        "is_palindrome": is_palindrome,
        "is_sequential": is_sequential,
        "is_letter_triplet": is_letter_triplet,
        "is_double_series": is_double_series,
    }
