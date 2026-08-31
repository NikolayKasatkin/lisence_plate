"""
Глубокий анализ паттернов, влияющих на цену красивого номера —
для подбора признаков "похожести" при расчёте рыночной медианы.

Проверяет явно названные гипотезы:
    - Москва дороже Московской области.
    - 2-значный регион дороже 3-значного.

И дополнительные (мои):
    - Повторяющиеся цифры (777, 111) — отдельная "семья" вне
      зависимости от конкретной повторяющейся цифры.
    - Круглые сотни (X00: 100, 200, ..., 900) — тоже "семья".
    - Цифры-палиндромы (121, 494).
    - "Зеркальные" буквы: буква1 совпадает с обеими буквами
      серии (ААА-паттерн) — самостоятельный признак.
    - Двойная серия (АА, ВВ — обе буквы серии одинаковые).

Два блока анализа:

A) Прямая регрессия log(price) ~ признаки ОДНОГО объявления —
   отвечает на "стоит ли Москва дороже области" напрямую.

B) Попарная регрессия |log(p_i)-log(p_j)| ~ признаки СОВПАДЕНИЯ
   пары объявлений, но с разложением цифр/серии на позиции
   и "семейными" признаками — отвечает на "надо ли сравнивать
   100 c 200/300" отдельно от точного совпадения.

Запуск:
    docker exec specnomer_monitor python -m app.scripts.analyze_price_patterns
"""

import asyncio
import logging
import math
import random
import time

import httpx

from app.pricing.region_groups import REGION_GROUPS, get_region_group

from app.scripts.derive_similarity_weights import (
    fetch_autonomera_broad,
    fetch_autonomera_targeted_digits,
    fetch_autonomera_targeted_letters,
    fetch_specnomer_broad,
    fetch_specnomer_letter_masks,
    fetch_specnomer_targeted,
    fit_ols,
    parse_price,
    random_digit_masks,
    random_letter_masks,
)

from app.plate_ai.parser import normalize_number

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)

logger = logging.getLogger(__name__)

MAX_PAIRS = 200_000

# Гипотеза пользователя: эти буквенные комбинации (буква1+серия)
# считаются "статусными" и должны стоить дороже, независимо от
# цифр. ААА/ВВВ/ККК/ООО уже покрыты is_letter_triplet, АОО/МОО/
# АММ — is_double_series, но АМР/ЕКХ/АМО/МАР — это 3 РАЗНЫЕ буквы,
# ни одним существующим признаком не покрыты и регрессией раньше
# не проверялись.
NAMED_LETTER_COMBOS = [
    "ААА", "ВВВ", "ККК",
    "АМР", "ЕКХ", "АМО", "АММ", "МАР",
    "ООО", "АОО", "МОО",
]


# =============================================================
# Признаки одного номера
# =============================================================


def extract_number_features(number: str) -> dict | None:

    normalized = normalize_number(number)

    if not normalized:
        return None

    letter1 = normalized[0]
    digits = normalized[1:4]
    series = normalized[4:6]
    region = normalized[6:]

    group = get_region_group(normalized)

    if group is None:
        # Работаем только с Москвой/областью — там же, где
        # работает весь остальной пайплайн.
        return None

    d = [int(ch) for ch in digits]

    is_repeating = d[0] == d[1] == d[2]
    is_round_hundred = digits[1] == "0" and digits[2] == "0"
    is_low_number = digits[0] == "0" and digits[1] == "0"
    is_palindrome = digits == digits[::-1]
    is_sequential_up = d[1] == d[0] + 1 and d[2] == d[1] + 1
    is_sequential_down = d[1] == d[0] - 1 and d[2] == d[1] - 1
    is_named_combo = (letter1 + series) in NAMED_LETTER_COMBOS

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
        "region_group": group,
        "region_len2": 1 if len(region) == 2 else 0,
        "is_moscow": 1 if group == "moscow" else 0,
        "digit_sum": sum(d),
        "is_repeating": 1 if is_repeating else 0,
        "is_round_hundred": 1 if is_round_hundred else 0,
        "is_low_number": 1 if (is_low_number and not is_repeating) else 0,
        "is_palindrome": 1 if (is_palindrome and not is_repeating) else 0,
        "is_sequential": 1 if (is_sequential_up or is_sequential_down) else 0,
        "is_letter_triplet": 1 if (letter1 == series[0] == series[1]) else 0,
        "is_double_series": 1 if (series[0] == series[1]) else 0,
        "is_named_combo": 1 if is_named_combo else 0,
    }


def collect_records(raw_listings: list[dict]) -> list[dict]:

    records = []
    seen = set()

    for item in raw_listings:

        price = parse_price(item.get("price"))

        if price is None or price <= 0:
            continue

        features = extract_number_features(item.get("number"))

        if not features:
            continue

        key = (features["number"], price)

        if key in seen:
            continue

        seen.add(key)

        features["price"] = price

        records.append(features)

    return records


# =============================================================
# A) Прямая регрессия log(price) ~ признаки номера
# =============================================================


LEVEL_FEATURES = [
    "region_len2",
    "is_moscow",
    "is_repeating",
    "is_round_hundred",
    "is_low_number",
    "is_palindrome",
    "is_sequential",
    "is_letter_triplet",
    "is_double_series",
    "is_named_combo",
]


def report_level_regression(records: list[dict]):

    print()
    print("=" * 70)
    print("A) ПРЯМАЯ РЕГРЕССИЯ: log(price) ~ признаки номера")
    print("=" * 70)
    print(f"Объявлений: {len(records)}")

    for name in LEVEL_FEATURES:
        count = sum(r[name] for r in records)
        print(
            f"  {name}: {count} из {len(records)} "
            f"({100 * count / len(records):.1f}%)"
        )

    rows = [
        [1.0] + [float(r[name]) for name in LEVEL_FEATURES]
        for r in records
    ]

    targets = [math.log(r["price"]) for r in records]

    beta, r_squared = fit_ols(rows, targets)

    print()
    print(f"Intercept (базовый log-price): {beta[0]:.4f}")

    for name, b in zip(LEVEL_FEATURES, beta[1:]):
        # Коэффициент в log-price ~ % изменения цены.
        pct = (math.exp(b) - 1) * 100
        print(f"  {name}: {b:+.4f}  (~{pct:+.1f}% к цене)")

    print(f"R^2: {r_squared:.4f}")
    print("=" * 70)


# =============================================================
# B) Попарная регрессия с разложением на позиции + "семьи"
# =============================================================


PAIR_FEATURES = [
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
    "both_named_combo",
]


def build_pair_features(a: dict, b: dict) -> dict:

    return {
        "digit1_match": int(a["digit1"] == b["digit1"]),
        "digit2_match": int(a["digit2"] == b["digit2"]),
        "digit3_match": int(a["digit3"] == b["digit3"]),
        "series1_match": int(a["series1"] == b["series1"]),
        "series2_match": int(a["series2"] == b["series2"]),
        "letter1_match": int(a["letter1"] == b["letter1"]),
        "region_match": int(a["region"] == b["region"]),
        "region_len_match": int(a["region_len2"] == b["region_len2"]),
        "region_group_match": int(a["region_group"] == b["region_group"]),
        # "Семейные" признаки: оба принадлежат одному паттерну,
        # НЕЗАВИСИМО от того, совпадают ли сами цифры/буквы.
        # Это прямой тест идеи "100 сравнивать с 200, 300...".
        "both_repeating": int(a["is_repeating"] and b["is_repeating"]),
        "both_round_hundred": int(a["is_round_hundred"] and b["is_round_hundred"]),
        "both_low_number": int(a["is_low_number"] and b["is_low_number"]),
        "both_palindrome": int(a["is_palindrome"] and b["is_palindrome"]),
        "both_letter_triplet": int(a["is_letter_triplet"] and b["is_letter_triplet"]),
        "both_double_series": int(a["is_double_series"] and b["is_double_series"]),
        "both_named_combo": int(a["is_named_combo"] and b["is_named_combo"]),
    }


def report_pair_regression(records: list[dict]):

    n = len(records)
    all_pairs_count = n * (n - 1) // 2

    print()
    print("=" * 70)
    print("B) ПОПАРНАЯ РЕГРЕССИЯ: |log(p_i)-log(p_j)| ~ разложенные признаки")
    print("=" * 70)
    print(f"Записей: {n} -> возможных пар: {all_pairs_count}")

    if all_pairs_count <= MAX_PAIRS:
        index_pairs = [(i, j) for i in range(n) for j in range(i + 1, n)]
    else:
        index_pairs = set()
        while len(index_pairs) < MAX_PAIRS:
            i = random.randrange(n)
            j = random.randrange(n)
            if i != j:
                index_pairs.add((min(i, j), max(i, j)))
        index_pairs = list(index_pairs)

    pairs = []

    for i, j in index_pairs:

        a, b = records[i], records[j]

        feats = build_pair_features(a, b)
        feats["log_gap"] = abs(math.log(a["price"]) - math.log(b["price"]))

        pairs.append(feats)

    print(f"Пар в анализе: {len(pairs)}")
    print()

    for name in PAIR_FEATURES:
        count = sum(p[name] for p in pairs)
        print(
            f"  {name}: {count} из {len(pairs)} "
            f"({100 * count / len(pairs):.2f}%)"
        )

    rows = [
        [1.0] + [float(p[name]) for name in PAIR_FEATURES]
        for p in pairs
    ]

    targets = [p["log_gap"] for p in pairs]

    beta, r_squared = fit_ols(rows, targets)

    print()
    print(f"Intercept: {beta[0]:.4f}")

    coefs = list(zip(PAIR_FEATURES, beta[1:]))

    for name, b in sorted(coefs, key=lambda kv: kv[1]):
        print(f"  {name}: {b:+.4f}")

    print(f"R^2: {r_squared:.4f}")

    raw_weights = {name: max(-b, 0) for name, b in coefs}
    total = sum(raw_weights.values())

    print()
    print("Нормированные веса (0..100, только положительный эффект):")

    if total > 0:
        for name, value in sorted(raw_weights.items(), key=lambda kv: -kv[1]):
            if value > 0:
                print(f"  {name}: {round(100 * value / total)}")

    print("=" * 70)


# =============================================================
# main
# =============================================================


async def main():

    started = time.monotonic()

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

        letter_series_masks = list(
            dict.fromkeys(NAMED_LETTER_COMBOS + random_letter_masks(10))
        )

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

    all_raw = (
        broad_specnomer
        + broad_autonomera
        + targeted_specnomer_digits
        + targeted_autonomera_digits
        + targeted_specnomer_letters
        + targeted_autonomera_letters
    )

    records = collect_records(all_raw)

    logger.info(
        "Валидных записей (Москва/область, номер+цена, без дублей): %s "
        "из %s сырых",
        len(records),
        len(all_raw),
    )

    if len(records) < 30:
        logger.error("Слишком мало данных (%s записей).", len(records))
        return

    report_level_regression(records)
    report_pair_regression(records)

    logger.info("Готово за %.1f сек.", time.monotonic() - started)


if __name__ == "__main__":
    asyncio.run(main())
