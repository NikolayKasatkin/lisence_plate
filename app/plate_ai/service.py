import re

from app.plate_ai.client import recognize_photos
from app.pricing.aggregator import enrich_text


PLATE_PATTERN = re.compile(
    r"(?i)"
    r"[АВЕКМНОРСТУХABEKMHOPCTYX]"
    r"\d{3}"
    r"[АВЕКМНОРСТУХABEKMHOPCTYX]{2}"
    r"\d{2,3}"
)


async def enrich_text_with_ai(
    text: str,
    media=None,
) -> str:
    """
    1. Если номер есть в тексте —
       используем существующий aggregator.

    2. Если номера в тексте нет и есть фото —
       используем plate-ai.

    3. Для каждого найденного AI номера
       запускаем существующий aggregator.
    """

    text = text or ""

    # --------------------------------------------------
    # 1. Номер уже есть в тексте
    # --------------------------------------------------

    if PLATE_PATTERN.search(text):
        return await enrich_text(text)

    # --------------------------------------------------
    # 2. Номера в тексте нет
    # --------------------------------------------------

    if not media:
        return await enrich_text(text)

    ai_numbers = await recognize_photos(
        media
    )

    if not ai_numbers:
        return await enrich_text(text)

    # --------------------------------------------------
    # 3. Проверяем каждый номер через агрегатор
    # --------------------------------------------------

    result_text = text

    footers = []

    for item in ai_numbers:

        number = item.get("number")

        if not number:
            continue

        enriched = await enrich_text(
            number
        )

        if enriched:
            footers.append(
                f"🤖 Номер на фото: {number}\n"
                f"{enriched}"
            )

    if footers:

        if result_text:
            result_text += "\n\n"

        result_text += (
            "\n\n━━━━━━━━━━━━━━\n"
            + "\n\n".join(footers)
        )

    return result_text