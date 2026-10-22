import json
import logging
import math
import os
import re
from pathlib import Path

logger = logging.getLogger(__name__)

# Обучена на data/exports/plates_training_features (руками проставленные
# реперные цены — см. app/scripts/train_reference_catboost.py), НЕ на
# спарсенных ценах с сайтов, как price_model.py/price_model_v2.py.
# Датасет собирался только локально, но модель (и lookup ниже) —
# статические файлы, скопированные в models/ и на прод вручную (scp,
# не через git — сама обучающая таблица в проде не нужна и её там
# нет).
MODEL_PATH = Path(
    os.getenv(
        "REFERENCE_PRICE_MODEL_PATH",
        "/app/models/catboost_reference_model.cbm",
    )
)

# Точные совпадения (серия+номер+регион), которые реально есть в
# обучающей таблице (plate_training_prices, только строки с ОБОИМИ
# заполненными полями — "серия сама по себе"/"номер сам по себе" не
# считаются, это не цена конкретного номера) — для них отдаём цену
# из датасета напрямую, без прогона через модель: модель обучена со
# сглаживанием (регуляризация против переобучения на редких
# комбинациях), поэтому даже на знакомой строке она не обязана выдать
# точно то же число, что было в обучении.
LOOKUP_PATH = Path(
    os.getenv(
        "REFERENCE_PRICE_LOOKUP_PATH",
        "/app/models/reference_price_lookup.json",
    )
)

CAT_FEATURES = [
    "letter_category",
    "digit_category",
    "region",
    "region_area",
    "region_era",
    "series",
    "number",
]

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

# Те же списки, что при подготовке data/exports/plates_reference_template.xlsx
# (app/scripts/build_reference_template.py) — границы категорий должны
# совпадать между обучением и инференсом.
SPECIAL_SERIES = {"АМР", "СКР", "ЕКХ", "ОКС", "КХА", "МОО", "ОКО", "ЕОР"}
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
    М803ММ150 -> словарь признаков в том же формате, что
    plate_training_features в БД (см. app/scripts/
    train_reference_catboost.py) — letter_category/digit_category
    определяются той же логикой, что при разметке датасета.

    None, если номер не разбирается на буква-3цифры-2буквы-регион,
    либо регион за пределами 13 кодов, на которых обучена модель.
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


_model = None
_lookup = None


def _load():
    global _model

    if _model is not None:
        return _model

    if not MODEL_PATH.exists():
        logger.warning(
            "Reference price model not found at %s — "
            "/predict-price-reference will 503",
            MODEL_PATH,
        )
        return None

    from catboost import CatBoostRegressor

    model = CatBoostRegressor()
    model.load_model(str(MODEL_PATH))

    _model = model

    logger.info("Reference price model loaded from %s", MODEL_PATH)

    return _model


def _load_lookup() -> dict:
    global _lookup

    if _lookup is not None:
        return _lookup

    if not LOOKUP_PATH.exists():
        logger.warning(
            "Reference price lookup not found at %s — "
            "exact-match short-circuit disabled",
            LOOKUP_PATH,
        )
        _lookup = {}
        return _lookup

    with open(LOOKUP_PATH, encoding="utf-8") as f:
        _lookup = json.load(f)

    logger.info(
        "Reference price lookup loaded from %s: %s записей",
        LOOKUP_PATH,
        len(_lookup),
    )

    return _lookup


def predict_reference_price(number: str) -> dict | None:
    """
    Прогноз по модели, обученной на реперных точках (см. модуль-докстринг).

    None, если модель не обучена (нет файла) ИЛИ номер некорректен/регион
    не из 13 поддерживаемых — вызывающий код сам различает эти случаи
    по наличию файла, если это важно.
    """

    model = _load()

    if model is None:
        return None

    features = extract_reference_features(number)

    if not features:
        return None

    lookup_key = (
        f"{features['series']}|{features['digits']}|{features['region']}"
    )

    exact_price = _load_lookup().get(lookup_key)

    if exact_price is not None:

        return {
            "number": features["number"],
            "predicted_price": exact_price,
            "letter_category": features["letter_category"],
            "digit_category": features["digit_category"],
            "source": "dataset",
        }

    # Не берём features[name] по имени из CAT_FEATURES напрямую:
    # "number" в этом словаре — весь номер ("А111АА77", см. ниже), а
    # колонка "number" в обучающей таблице — только 3 цифры (digits).
    # Раньше здесь по ошибке передавался весь номер, которого модель
    # при обучении не видела, и прогноз уезжал в сторону.
    row = [[
        features["letter_category"],
        features["digit_category"],
        features["region"],
        features["region_area"],
        features["region_era"],
        features["series"],
        features["digits"],
    ]]

    log_price = float(model.predict(row)[0])

    return {
        "number": features["number"],
        "predicted_price": round(math.exp(log_price)),
        "letter_category": features["letter_category"],
        "digit_category": features["digit_category"],
        "source": "model",
    }
