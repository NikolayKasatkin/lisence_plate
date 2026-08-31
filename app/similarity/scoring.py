import os

from app.plate_ai.parser import normalize_number
from app.pricing.region_groups import get_region_group

# Веса выведены эмпирически из попарной регрессии
# |log(price_i)-log(price_j)| ~ признаки на реальных объявлениях
# Specnomer/Autonomera777 (app/scripts/analyze_price_patterns.py,
# блок B, прогон на 6825 записях). Подробности и обоснование
# каждого веса — docs/similarity-patterns.md.
#
# both_palindrome НЕ включён: даёт самый большой коэффициент в
# попарной регрессии, но выборка пар крошечная (0.17%) и эффект
# в прямой регрессии цены намного скромнее (+35%, не тянет на вес
# "наравне с both_repeating") — надёжность сигнала под вопросом.
#
# digit1_match исключён — единственный признак с ПРОТИВОПОЛОЖНЫМ
# знаком (совпадение НЕ предсказывает близость цены). letter1_match/
# series1_match/both_double_series — тоже не показали независимого
# положительного эффекта.
WEIGHT_BOTH_REPEATING = float(os.getenv("SIMILARITY_WEIGHT_BOTH_REPEATING", "22"))
WEIGHT_REGION_LEN_MATCH = float(os.getenv("SIMILARITY_WEIGHT_REGION_LEN_MATCH", "16"))
WEIGHT_BOTH_LOW_NUMBER = float(os.getenv("SIMILARITY_WEIGHT_BOTH_LOW_NUMBER", "16"))
WEIGHT_BOTH_ROUND_HUNDRED = float(os.getenv("SIMILARITY_WEIGHT_BOTH_ROUND_HUNDRED", "14"))
WEIGHT_DIGIT2_MATCH = float(os.getenv("SIMILARITY_WEIGHT_DIGIT2_MATCH", "10"))
WEIGHT_REGION_MATCH = float(os.getenv("SIMILARITY_WEIGHT_REGION_MATCH", "10"))
WEIGHT_BOTH_LETTER_TRIPLET = float(os.getenv("SIMILARITY_WEIGHT_BOTH_LETTER_TRIPLET", "6"))
WEIGHT_DIGIT3_MATCH = float(os.getenv("SIMILARITY_WEIGHT_DIGIT3_MATCH", "5"))
WEIGHT_REGION_GROUP_MATCH = float(os.getenv("SIMILARITY_WEIGHT_REGION_GROUP_MATCH", "1"))

# ВАЖНО: у "обычных" номеров (без спецпаттерна) максимально
# достижимый score — около 42 (region_len_match + region_match +
# digit2_match + digit3_match + region_group_match). Порог должен
# оставаться заметно ниже этого потолка, иначе "похожих не
# найдено" почти всегда для большинства номеров.
DEFAULT_THRESHOLD = float(os.getenv("SIMILARITY_DEFAULT_THRESHOLD", "20"))

# Кандидатов и так тянем на порядок больше (все страницы
# digit/letter-масок с обеих площадок) — limit только
# урезает финальный ответ, не экономит на запросах, поэтому
# дефолт держим повыше для более устойчивого перцентиля.
DEFAULT_LIMIT = int(os.getenv("SIMILARITY_DEFAULT_LIMIT", "100"))

# Если после фильтра по score похожих объявлений меньше этого
# числа — сигнал (перцентиль/медиана) не используется вовсе,
# а не "принимается на веру" на маленькой выборке.
MIN_SAMPLE_SIZE = int(os.getenv("SIMILARITY_MIN_SAMPLE_SIZE", "5"))

# Границы "рыночного диапазона" в /evaluate-ols — взвешенные
# перцентили (не 0/100, чтобы не тянуть диапазон на выбросы:
# опечатки в цене, шуточные объявления по 1 рублю и т.п.).
RANGE_LOW_PERCENTILE = float(os.getenv("SIMILARITY_RANGE_LOW_PERCENTILE", "25"))
RANGE_HIGH_PERCENTILE = float(os.getenv("SIMILARITY_RANGE_HIGH_PERCENTILE", "75"))


def extract_features(number: str) -> dict | None:
    """
    А777АА77 -> {
        letter1: "А", digits: "777", series: "АА", region: "77",
        digit1/2/3, series1/2, region_len2, region_group,
        is_repeating (все 3 цифры одинаковые, кроме 777 — см. ниже),
        is_round_hundred (последние 2 цифры "00", например X00),
        is_low_number (первые 2 цифры "00", например 00X),
        is_letter_triplet (буква1 == обе буквы серии),
    }
    """

    normalized = normalize_number(number)

    if not normalized:
        return None

    letter1 = normalized[0]
    digits = normalized[1:4]
    series = normalized[4:6]
    region = normalized[6:]

    is_repeating = digits[0] == digits[1] == digits[2]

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
        "region_group": get_region_group(normalized),
        "is_repeating": is_repeating,
        "is_round_hundred": digits[1] == "0" and digits[2] == "0",
        "is_low_number": (
            digits[0] == "0" and digits[1] == "0" and not is_repeating
        ),
        "is_letter_triplet": letter1 == series[0] == series[1],
    }


def similarity_score(source: dict, candidate: dict) -> int:
    """
    source/candidate: результат extract_features().

    "Семейные" признаки (both_repeating/both_round_hundred/
    both_low_number/both_letter_triplet) сработают, даже если
    конкретные цифры/буквы разные — например 777 и 555 оба
    повторяющиеся, 100 и 300 оба круглая сотня, 001 и 003 оба
    "00X". Это оказалось информативнее точного совпадения цифр
    (см. docs/similarity-patterns.md).
    """

    score = 0.0

    if source["is_repeating"] and candidate["is_repeating"]:
        score += WEIGHT_BOTH_REPEATING

    if source["region_len2"] == candidate["region_len2"]:
        score += WEIGHT_REGION_LEN_MATCH

    if source["is_low_number"] and candidate["is_low_number"]:
        score += WEIGHT_BOTH_LOW_NUMBER

    if source["is_round_hundred"] and candidate["is_round_hundred"]:
        score += WEIGHT_BOTH_ROUND_HUNDRED

    if source["digit2"] == candidate["digit2"]:
        score += WEIGHT_DIGIT2_MATCH

    if source["region"] == candidate["region"]:
        score += WEIGHT_REGION_MATCH

    if source["is_letter_triplet"] and candidate["is_letter_triplet"]:
        score += WEIGHT_BOTH_LETTER_TRIPLET

    if source["digit3"] == candidate["digit3"]:
        score += WEIGHT_DIGIT3_MATCH

    if (
        source["region_group"]
        and source["region_group"] == candidate["region_group"]
    ):
        score += WEIGHT_REGION_GROUP_MATCH

    return round(score)


def weighted_quantile(
    prices_with_weights: list[tuple[int, float]],
    q: float,
) -> int | None:
    """
    Взвешенный перцентиль: чем выше similarity score объявления,
    тем сильнее его цена тянет границу диапазона на себя — а не
    "один голос с объявления", как в обычной медиане/перцентиле.

    prices_with_weights: [(price, score), ...]
    q: 0-100 (25 = 25-й перцентиль)

    Реализация — взвешенная функция распределения (ступенчатая,
    без интерполяции): сортируем по цене, идём по накопленному
    весу, отдаём первую цену, где накопленный вес пересёк q% от
    общего веса.
    """

    if not prices_with_weights:
        return None

    total_weight = sum(w for _, w in prices_with_weights)

    if total_weight <= 0:
        return None

    ordered = sorted(prices_with_weights, key=lambda pw: pw[0])

    target = (q / 100) * total_weight

    cumulative = 0.0

    for price, weight in ordered:

        cumulative += weight

        if cumulative >= target:
            return price

    return ordered[-1][0]


def weighted_percentile_rank(
    price: int,
    prices_with_weights: list[tuple[int, float]],
) -> int | None:
    """
    "Дешевле скольки % (взвешенных по похожести) объявлений"
    находится price. Похожие объявления голосуют "весомее",
    чем едва прошедшие порог.

    Равные цены считаются наполовину (mid-rank), как и в
    невзвешенной версии.
    """

    total_weight = sum(w for _, w in prices_with_weights)

    if total_weight <= 0:
        return None

    cheaper_weight = sum(
        w for p, w in prices_with_weights if p > price
    )

    equal_weight = sum(
        w for p, w in prices_with_weights if p == price
    )

    return round(
        100 * (cheaper_weight + 0.5 * equal_weight) / total_weight
    )
