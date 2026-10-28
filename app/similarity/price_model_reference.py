import json
import logging
import math
import os
import re
from pathlib import Path

logger = logging.getLogger(__name__)

# Основной путь — lookup по реперным точкам (plate_training_prices,
# собрано локально), БЕЗ машинного обучения. История: CatBoost и
# линейная регрессия обе давали нестабильные/сильно промахивающиеся
# прогнозы на номерах с одной "обычной" стороной (серия ХНС/ТТВ/РАН
# и т.п., никогда не встречавшихся в обучении), потому что боролись с
# комбинацией признаков там, где для 85% реальных номеров правильный
# ответ — это просто цена ОДНОЙ особой стороны (другая обычная и не
# добавляет ничего). Прямой lookup по иерархии точности решает это
# ровно и без сюрпризов:
#
#   1. Точное совпадение (серия+номер+регион)
#   2. Обе стороны обычные -> базовая цена региона
#   3. Одна сторона особая -> точный эталон именно этой стороны
#      (конкретная серия/число), другая сторона игнорируется
#      (не добавляет и не вычитает ничего)
#   4. Обе стороны особые -> медиана по реально оценённым руками
#      комбинациям именно этой пары категорий (тут нет чистой
#      формулы — проверяли умножение/сумму/max, ничего не подошло
#      лучше медианы по факту)
#   5. Если вообще ничего из таблиц не нашлось (совсем новая
#      категория/регион без единой реперной точки) — запасной
#      вариант: прогоняем через CatBoost (app/scripts/
#      train_reference_catboost.py), который хоть как-то
#      экстраполирует, лучше, чем совсем ничего не вернуть.
#
# ~85% реальных номеров попадают в (2)/(3) и получают точный эталон
# без приближений; ~15% ("обе особые") идут в (4); CatBoost (5) —
# крайний случай, когда и этого нет.
LOOKUP_PATH = Path(
    os.getenv(
        "REFERENCE_LOOKUP_PATH",
        "/app/models/reference_lookup_tables.json",
    )
)

MODEL_PATH = Path(
    os.getenv(
        "REFERENCE_PRICE_MODEL_PATH",
        "/app/models/catboost_reference_model.cbm",
    )
)

RUS_LETTERS = "АВЕКМНОРСТУХ"

PLATE_RE = re.compile(
    rf"^([{RUS_LETTERS}])(\d)(\d)(\d)([{RUS_LETTERS}])([{RUS_LETTERS}])(\d{{2,3}})$"
)

ALLOWED_REGIONS = {
    "77", "97", "99", "177", "197", "199", "777",
    "50", "90", "150", "190", "750", "790",
}
MOSCOW_REGIONS = {"77", "97", "99", "177", "197", "199", "777"}
OLD_REGIONS = {"77", "97", "99", "50", "90"}

SPECIAL_SERIES = {
    "АМР", "СКР", "ЕКХ", "ОКС", "КХА", "МОО", "ОКО", "ЕОР",
    "АМО", "ОМР",
    # "*ОО" — отдельная статусная группа (последние 2 буквы ОО).
    "РОО", "КОО", "СОО", "ЕОО", "УОО", "НОО", "ХОО", "ТОО",
    "АОО", "ВОО",
}
MEANINGFUL_LETTERS = {
    "КОТ", "СОН", "НОС", "РАК", "СОК", "ТОК", "РОК", "МОХ",
    "ВЕК", "ВОР", "КОН", "МЕХ", "СЕВ", "НЕТ", "МАК", "РОТ",
    "СОМ", "ТОМ", "КОМ", "МОР", "СОР", "МАР", "ОСА", "УХО",
}


def letter_category(series: str) -> str:

    if series in SPECIAL_SERIES:
        return "Спец серии"

    if series[0] == series[1] == series[2]:
        return "Одинаковые буквы"

    if series[0] == series[2] and series[0] != series[1]:
        return "Симметричные буквы"

    if series in MEANINGFUL_LETTERS:
        return "Смысловые буквы"

    return "нет"


def digit_category(digits: str) -> str:

    value = int(digits)

    if 1 <= value <= 10:
        return "Первая десятка"

    if 11 <= value <= 99:
        return "Первая сотня"

    if value % 100 == 0 and value != 0:
        return "Круглые сотни"

    if digits[0] == digits[1] == digits[2]:
        return "Одинаковые цифры"

    if digits[0] == digits[2] and digits[0] != digits[1]:
        return "Симметричные цифры"

    return "нет"


def extract_reference_features(number: str) -> dict | None:
    """
    М803ММ150 -> словарь признаков (та же разметка, что при
    подготовке датасета).

    None, если номер не разбирается на буква-3цифры-2буквы-регион,
    либо регион за пределами 13 поддерживаемых кодов.
    """

    match = PLATE_RE.match((number or "").strip().upper())

    if not match:
        return None

    letter1, d1, d2, d3, letter2a, letter2b, region = match.groups()

    if region not in ALLOWED_REGIONS:
        return None

    series = f"{letter1}{letter2a}{letter2b}"
    digits = f"{d1}{d2}{d3}"

    return {
        "number": number.strip().upper(),
        "letter_category": letter_category(series),
        "digit_category": digit_category(digits),
        "region": region,
        "region_area": "moscow" if region in MOSCOW_REGIONS else "oblast",
        "region_era": "old" if region in OLD_REGIONS else "new",
        "series": series,
        "digits": digits,
    }


_lookup = None


def _load_lookup() -> dict | None:
    global _lookup

    if _lookup is not None:
        return _lookup

    if not LOOKUP_PATH.exists():
        logger.warning(
            "Reference lookup tables not found at %s — "
            "/predict-price-reference will 503",
            LOOKUP_PATH,
        )
        return None

    with open(LOOKUP_PATH, encoding="utf-8") as f:
        _lookup = json.load(f)

    logger.info(
        "Reference lookup tables loaded from %s: %s точных совпадений",
        LOOKUP_PATH,
        len(_lookup.get("exact", {})),
    )

    return _lookup


_model = None


def _load_model():
    global _model

    if _model is not None:
        return _model

    if not MODEL_PATH.exists():
        logger.warning(
            "Reference price model not found at %s — "
            "no fallback for lookup misses",
            MODEL_PATH,
        )
        return None

    from catboost import CatBoostRegressor

    model = CatBoostRegressor()
    model.load_model(str(MODEL_PATH))

    _model = model

    logger.info("Reference price fallback model loaded from %s", MODEL_PATH)

    return _model


def predict_reference_price(number: str) -> dict | None:
    """
    См. модуль-докстринг для иерархии lookup'а.

    None, если таблиц нет на диске ИЛИ номер некорректен/регион не
    из 13 поддерживаемых.
    """

    tables = _load_lookup()

    if tables is None:
        return None

    features = extract_reference_features(number)

    if not features:
        return None

    series = features["series"]
    digits = features["digits"]
    region = features["region"]
    letter_cat = features["letter_category"]
    digit_cat = features["digit_category"]

    letter_special = letter_cat != "нет"
    digit_special = digit_cat != "нет"

    price = None
    source = None

    # 1. Точное совпадение.
    price = tables["exact"].get(f"{series}|{digits}|{region}")
    if price is not None:
        source = "exact"

    # 2. Обе обычные -> база региона.
    if price is None and not letter_special and not digit_special:
        price = tables["baseline"].get(region)
        source = "baseline"

    # 3. Одна сторона особая -> точный эталон этой стороны (с
    # категорийным фолбэком, если именно этой серии/числа нет).
    if price is None and letter_special and not digit_special:
        price = tables["letter_anchor"].get(f"{series}|{region}")
        source = "letter_anchor"
        if price is None:
            price = tables["letter_category_median"].get(f"{letter_cat}|{region}")
            source = "letter_category_median"

    if price is None and digit_special and not letter_special:
        price = tables["digit_anchor"].get(f"{digits}|{region}")
        source = "digit_anchor"
        if price is None:
            price = tables["digit_category_median"].get(f"{digit_cat}|{region}")
            source = "digit_category_median"

    # 4. Обе особые — тут нет чистой формулы (проверяли умножение,
    # сумму, max — всё хуже), но и плоская медиана по категории
    # опасна: "Спец серии" внутри себя разномастна (ЕОР=50к сама по
    # себе, АМР=7.5М — в 150 раз дороже), и медиана по паре "Спец
    # серии + Первая сотня" может целиком состоять из примеров АМР/
    # СКР и присвоить их цену дешёвой ЕОР.
    #
    # Вместо абсолютной медианы берём типичный МНОЖИТЕЛЬ (combo /
    # alone), который куда стабильнее между разными сериями/цифрами
    # одной категории, и применяем его к ТОЧНОМУ собственному
    # эталону именно этой серии/цифры — так премия за цифру
    # масштабируется от реальной цены ЕОР, а не от цены АМР.
    if price is None and letter_special and digit_special:

        letter_value = tables["letter_anchor"].get(f"{series}|{region}")
        digit_value = tables["digit_anchor"].get(f"{digits}|{region}")

        via_digit_ratio = None
        via_letter_ratio = None

        if letter_value is not None:
            ratio = tables["digit_ratio_median"].get(f"{digit_cat}|{region}")
            if ratio is not None:
                via_digit_ratio = letter_value * ratio

        if digit_value is not None:
            ratio = tables["letter_ratio_median"].get(f"{letter_cat}|{region}")
            if ratio is not None:
                via_letter_ratio = digit_value * ratio

        if via_digit_ratio is not None and via_letter_ratio is not None:
            price = (via_digit_ratio * via_letter_ratio) ** 0.5
            source = "both_special_ratio"
        elif via_digit_ratio is not None:
            price = via_digit_ratio
            source = "both_special_ratio"
        elif via_letter_ratio is not None:
            price = via_letter_ratio
            source = "both_special_ratio"
        else:
            category = f"{letter_cat} + {digit_cat}"
            price = tables["both_special_median"].get(f"{category}|{region}")
            source = "both_special_median"

    # 5. Совсем ничего не нашлось ни в одной таблице (редкая
    # категория/регион без единой реперной точки) -> CatBoost как
    # последний рубеж, лучше приблизительный прогноз, чем ничего.
    if price is None:

        model = _load_model()

        if model is None:
            return None

        row = [[
            letter_cat,
            digit_cat,
            region,
            features["region_area"],
            features["region_era"],
            series,
            digits,
        ]]

        try:
            log_price = float(model.predict(row)[0])
            price = math.exp(log_price)
            source = "model_fallback"
        except Exception:
            logger.exception("Fallback CatBoost predict failed: %s", number)
            return None

    return {
        "number": features["number"],
        "predicted_price": round(price),
        "letter_category": letter_cat,
        "digit_category": digit_cat,
        "source": source,
    }
