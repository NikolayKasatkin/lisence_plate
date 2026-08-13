import logging

from app.config import SPECNOMER_API_URL
from app.specnomer.api_client import SpecnomerAPIClient
from app.specnomer.number_parser import extract_number
from app.specnomer.formatter import format_specnomer_result


logger = logging.getLogger(__name__)


client = SpecnomerAPIClient(
    base_url=SPECNOMER_API_URL,
    timeout=30,
)


async def enrich_message(text: str | None) -> str:
    """
    Добавляет к сообщению результат проверки номера.

    Возможные результаты:

    Номер: А777АА777
    Цена: 220 000 ₽
    Источник: specnomer.org

    или:

    Номер: А777АА777
    Не найден на сайте

    или:

    Номер не распознан
    """

    if not text:
        return "Номер не распознан"

    number = extract_number(text)

    if not number:
        return "Номер не распознан"

    logger.info(
        "Recognized vehicle number: %s",
        number,
    )

    try:

        result = await client.search(number)

        return format_specnomer_result(
            number,
            result,
        )

    except Exception:

        logger.exception(
            "Specnomer API error for number: %s",
            number,
        )

        # Не ломаем основной парсер,
        # если Specnomer временно недоступен.
        return (
            f"Номер: {number}\n"
            f"Проверка на сайте временно недоступна"
        )