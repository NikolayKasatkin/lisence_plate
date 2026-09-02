import asyncio
import logging
import os

import httpx

from app.plate_ai.parser import RUSSIAN_LETTERS

logger = logging.getLogger(__name__)

SPECNOMER_API_URL = os.getenv(
    "SPECNOMER_API_URL",
    "http://specnomer:8000",
)

AUTONOMERA777_API_URL = os.getenv(
    "AUTONOMERA777_API_URL",
    "http://autonomera777:8002",
)

# 2 = Москва, 4 = Московская область (specnomer.org).
SPECNOMER_REGION2 = "2_4"

# 78 = Москва, 51 = Московская область (autonomera777.ru).
AUTONOMERA777_CITIES = ["78", "51"]

# Поиск "по семейству" (для 777 — ещё и 111,222...999; для
# круглой сотни — другие сотни; для буквы-тройни — другие буквы)
# сильно повышает точность (см. docs/similarity-patterns.md),
# но добавляет много запросов к сайтам -> дольше ответ.
# Можно выключить или сократить через env, если станет слишком
# медленно/сайты начнут отвечать с ошибками под нагрузкой.
ENABLE_FAMILY_SEARCH = (
    os.getenv("SIMILARITY_ENABLE_FAMILY_SEARCH", "true").lower() == "true"
)
FAMILY_SEARCH_EXTRA_VALUES = int(
    os.getenv("SIMILARITY_FAMILY_SEARCH_EXTRA_VALUES", "4")
)


def _interleaved(items: list[str]) -> list[str]:
    """
    Перемежает элементы по всему диапазону (0,5,1,6,2,7,...)
    вместо последовательного порядка (0,1,2,3...) — чтобы срез
    первых N (FAMILY_SEARCH_EXTRA_VALUES) всегда захватывал и
    низкие, и высокие значения. Последовательный порядок при
    небольшом лимите систематически отсекал бы старшие цифры
    (7,8,9 — одни из самых дорогих повторяющихся комбинаций) и
    занижал бы рыночную цену.
    """

    half = (len(items) + 1) // 2

    low, high = items[:half], items[half:]

    result = []

    for i in range(len(low)):

        result.append(low[i])

        if i < len(high):
            result.append(high[i])

    return result


# Порядок для повторяющихся цифр (000-999, включая 0) и для
# круглой сотни (100-900, без 0 — "000" не отдельный случай,
# уже покрыт как повторяющиеся) — перемешаны заранее один раз,
# а не при каждом запросе (см. family_digit_values).
DIGIT_ORDER_ALL = _interleaved(list("0123456789"))
DIGIT_ORDER_NONZERO = _interleaved(list("123456789"))
LETTER_ORDER = _interleaved(list(RUSSIAN_LETTERS))

# Для "00X" (001-009): "1" и "7" исключены — по данным 001
# (~910 тыс, статус "первого"/VIP-номера) и 007 (~630 тыс, эффект
# цифры 7, тот же что у 777) заметно дороже остальных 00X
# (250-400 тыс) — не сравнимая с ними "семья".
DIGIT_ORDER_00X = [d for d in DIGIT_ORDER_NONZERO if d not in ("1", "7")]

# Точный поиск по цифрам/буквам сам по себе даёт мало кандидатов
# для "обычных" (без спецпаттерна) номеров — тогда region_match/
# region_len_match не с чем сравнивать. Поэтому дополнительно
# тянем широкую выборку по региону (Москва+область) — не живым
# постраничным /browse-new (раньше это было
# SIMILARITY_BROAD_REGION_PAGES страниц ЖИВЫХ запросов К САЙТУ на
# каждый вызов), а из уже накопленной в БД истории specnomer
# (specnomer.price_history, см. /browse-cached в
# app/specnomer/api.py) — её и так постоянно пополняют монитор и
# любой другой трафик через specnomer. Один запрос вместо восьми.
BROAD_REGION_LIMIT = int(
    os.getenv("SIMILARITY_BROAD_REGION_LIMIT", "240")
)


async def fetch_specnomer(
    client: httpx.AsyncClient,
    mask: str,
) -> list[dict]:

    try:
        response = await client.post(
            f"{SPECNOMER_API_URL}/search",
            json={"number": mask, "region2": SPECNOMER_REGION2},
        )
        response.raise_for_status()

        return response.json().get("results", [])

    except Exception:
        logger.exception("Specnomer fetch failed: mask=%s", mask)
        return []


async def fetch_autonomera_digits(
    client: httpx.AsyncClient,
    digits: str,
) -> list[dict]:

    offers = []

    for city in AUTONOMERA777_CITIES:

        try:
            response = await client.post(
                f"{AUTONOMERA777_API_URL}/search-digits",
                json={"number": digits, "city": city},
            )
            response.raise_for_status()

            for item in response.json().get("offers", []):
                item["source"] = "autonomera777.ru"
                offers.append(item)

        except Exception:
            logger.exception(
                "Autonomera777 digits fetch failed: digits=%s city=%s",
                digits,
                city,
            )

    return offers


async def fetch_autonomera_letters(
    client: httpx.AsyncClient,
    letters: str,
) -> list[dict]:

    offers = []

    for city in AUTONOMERA777_CITIES:

        try:
            response = await client.post(
                f"{AUTONOMERA777_API_URL}/search-letters",
                json={"letters": letters, "city": city},
            )
            response.raise_for_status()

            for item in response.json().get("offers", []):
                item["source"] = "autonomera777.ru"
                offers.append(item)

        except Exception:
            logger.exception(
                "Autonomera777 letters fetch failed: letters=%s city=%s",
                letters,
                city,
            )

    return offers


async def fetch_specnomer_broad_cached(
    client: httpx.AsyncClient,
) -> list[dict]:

    try:
        response = await client.post(
            f"{SPECNOMER_API_URL}/browse-cached",
            json={"limit": BROAD_REGION_LIMIT},
        )
        response.raise_for_status()

        return response.json().get("results", [])

    except Exception:
        logger.exception("Specnomer broad (cached) fetch failed")
        return []


async def fetch_autonomera_broad(
    client: httpx.AsyncClient,
) -> list[dict]:
    """
    Широкая выборка Москва/область — БЕЗ похода на сайт, читает из
    autonomera777_listing (см. /browse-cached в
    app/autonomera777/api.py), которую и так пополняют монитор и
    любой другой трафик через этот сервис. Раньше это было 2 живых
    /browse-new запроса (по городу) на каждый вызов.
    """

    offers = []

    try:
        response = await client.post(
            f"{AUTONOMERA777_API_URL}/browse-cached",
            json={"limit": BROAD_REGION_LIMIT},
        )
        response.raise_for_status()

        for item in response.json().get("offers", []):
            item["source"] = "autonomera777.ru"
            offers.append(item)

    except Exception:
        logger.exception("Autonomera777 broad (cached) fetch failed")

    return offers


def family_digit_values(source: dict) -> list[str]:
    """
    Другие 3-значные комбинации того же "семейства" (повторяющиеся,
    круглая сотня X00, ИЛИ "00X"), кроме собственной — она уже
    покрыта точным поиском по маске.

    Порядок ФИКСИРОВАННЫЙ (не случайный) и ПЕРЕМЕШАННЫЙ по всему
    диапазону (DIGIT_ORDER_*, см. _interleaved) — для одного и
    того же номера всегда запрашивается один и тот же набор
    (иначе /evaluate-ols давал бы разные цифры на одинаковых
    запросах), и при этом даже небольшой лимит захватывает и
    низкие, и высокие цифры, а не только начало последовательности.

    777 ИСКЛЮЧЁН из семейства повторяющихся цифр, 001 и 007 — из
    "00X": по данным их медианы в 2-3 раза выше остальных членов
    своей же семьи (см. docs/similarity-patterns.md) — это не
    "ещё один член семьи", а отдельная ценовая категория. Если сам
    номер — одна из этих аномалий, у него нет сравнимой "семьи"
    вообще, семейный поиск для него не имеет смысла. Для круглых
    сотен такой аномалии у "700" не обнаружено — их не трогаем.
    """

    if not ENABLE_FAMILY_SEARCH:
        return []

    candidates = []

    if source["is_repeating"]:

        if source["digit1"] == "7":
            return []

        candidates = [
            d * 3
            for d in DIGIT_ORDER_ALL
            if d != source["digit1"] and d != "7"
        ]

    elif source["is_round_hundred"]:
        candidates = [
            f"{d}00" for d in DIGIT_ORDER_NONZERO if d != source["digit1"]
        ]

    elif source["is_low_number"]:

        if source["digit3"] in ("1", "7"):
            return []

        candidates = [
            f"00{d}" for d in DIGIT_ORDER_00X if d != source["digit3"]
        ]

    return candidates[:FAMILY_SEARCH_EXTRA_VALUES]


def family_letter_triplets(source: dict) -> list[str]:
    """
    Другие буквы-"тройни" (буква1 == обе буквы серии), кроме
    собственной буквы. Порядок фиксированный — см. причину в
    family_digit_values().
    """

    if not ENABLE_FAMILY_SEARCH or not source["is_letter_triplet"]:
        return []

    others = [ch for ch in LETTER_ORDER if ch != source["letter1"]]

    return [ch * 3 for ch in others[:FAMILY_SEARCH_EXTRA_VALUES]]


async def fetch_candidates(source: dict) -> list[dict]:
    """
    source: результат scoring.extract_features().

    Тянет кандидатов по маске цифр и маске букв (любые буквы/
    цифры соответственно) — с обеих площадок, плюс, если номер
    принадлежит особому "семейству" (повторяющиеся цифры /
    круглая сотня / буквы-тройня), дополнительно ищет ДРУГИХ
    представителей того же семейства — иначе, например, для 777
    мы бы никогда не нашли 555 как аналог, хотя по данным они
    ценятся похоже (docs/similarity-patterns.md).

    Регион не совпавших кандидатов не отбрасывается (это теперь
    мягкий бонус в score, а не жёсткий фильтр).

    Плюс широкая выборка по региону (без фильтра по цифрам/
    буквам вообще) — иначе для "обычных" номеров (без спецпаттерна)
    кандидатов почти не находится: region_match/region_len_match
    не с чем сравнивать, если весь пул уже отобран по точному
    совпадению цифр/букв.
    """

    digit_mask = f"*{source['digits']}**"
    letter_mask = f"{source['letter1']}***{source['series']}"
    letters = source["letter1"] + source["series"]

    async with httpx.AsyncClient(timeout=90) as client:

        tasks = [
            fetch_specnomer(client, digit_mask),
            fetch_specnomer(client, letter_mask),
            fetch_autonomera_digits(client, source["digits"]),
            fetch_autonomera_letters(client, letters),
            fetch_autonomera_broad(client),
            fetch_specnomer_broad_cached(client),
        ]

        for digits in family_digit_values(source):
            tasks.append(fetch_specnomer(client, f"*{digits}**"))
            tasks.append(fetch_autonomera_digits(client, digits))

        for triplet in family_letter_triplets(source):
            spec_mask = f"{triplet[0]}***{triplet[1]}{triplet[2]}"
            tasks.append(fetch_specnomer(client, spec_mask))
            tasks.append(fetch_autonomera_letters(client, triplet))

        results = await asyncio.gather(*tasks)

    candidates = []

    for group in results:
        candidates.extend(group)

    return candidates
