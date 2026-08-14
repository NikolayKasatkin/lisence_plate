import os
import logging

import httpx


logger = logging.getLogger(__name__)

PLATE_AI_URL = os.getenv(
    "PLATE_AI_URL",
    "http://plate-ai:8003",
)


async def recognize_photo(path: str) -> dict:
    """
    Отправляет одну фотографию в plate-ai.

    Возвращает:
    {
        "recognized": True,
        "count": 2,
        "numbers": [
            {
                "number": "А001АА99",
                "price": 25000000,
                "currency": "RUB"
            }
        ]
    }
    """

    try:
        with open(path, "rb") as file:

            async with httpx.AsyncClient(
                timeout=180
            ) as client:

                response = await client.post(
                    f"{PLATE_AI_URL}/recognize",
                    files={
                        "file": (
                            os.path.basename(path),
                            file,
                            "image/jpeg",
                        )
                    },
                )

                response.raise_for_status()

                return response.json()

    except Exception:
        logger.exception(
            "Plate AI failed for image: %s",
            path,
        )

        return {
            "recognized": False,
            "count": 0,
            "numbers": [],
        }


async def recognize_photos(media) -> list[dict]:
    """
    Отправляет все фотографии из сообщения
    в plate-ai.

    Возвращает единый список уникальных номеров.
    """

    photos = [
        path
        for path, file_type in media
        if file_type == "photo"
    ]

    if not photos:
        return []

    all_numbers = []
    seen = set()

    for path in photos:

        result = await recognize_photo(path)

        for item in result.get("numbers", []):

            number = item.get("number")

            if not number:
                continue

            if number in seen:
                continue

            seen.add(number)

            all_numbers.append(item)

    return all_numbers