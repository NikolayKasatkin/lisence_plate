import base64
import mimetypes
import os
from pathlib import Path

import httpx

from app.plate_ai.parser import parse_llm_response


OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"

OPENROUTER_API_KEY = os.getenv("OPENROUTER_API_KEY")

OPENROUTER_MODEL = os.getenv(
    "OPENROUTER_MODEL",
    "google/gemma-4-26b-a4b-it:free",
)


PROMPT = """
Проанализируй ВСЁ изображение.

Твоя задача — найти КАЖДЫЙ российский автомобильный
государственный номер, который виден на изображении.

Может быть:
- один автомобиль;
- несколько автомобилей;
- несколько номеров;
- номера на автомобилях на заднем плане.

Нужно вернуть ВСЕ найденные номера.

Российский госномер имеет формат:

А000АА00
или
А000АА000

Допустимые буквы российского госномера:

А, В, Е, К, М, Н, О, Р, С, Т, У, Х.

Для КАЖДОГО найденного номера также попробуй определить
цену автомобиля, если цена явно указана на изображении.

Игнорируй:
- пробег;
- год выпуска;
- VIN;
- телефоны;
- артикулы;
- номера объявлений;
- номера домов;
- другие цифры, которые не являются госномерами.

ОЧЕНЬ ВАЖНО:

1. Не останавливайся после первого найденного номера.
2. Просмотри всё изображение целиком.
3. Верни ВСЕ номера, которые можешь уверенно распознать.
4. Не придумывай номера.
5. Один номер должен встречаться в результате только один раз.
6. Если цена автомобиля не найдена — price = null.

Верни ТОЛЬКО JSON.

Формат ответа:

{
  "numbers": [
    {
      "number": "А000АА000",
      "price": 1500000,
      "currency": "RUB"
    },
    {
      "number": "В123ВС77",
      "price": null,
      "currency": null
    }
  ]
}

Если ни одного номера не найдено:

{
  "numbers": []
}
"""


def image_to_data_url(file_path: str) -> str:
    path = Path(file_path)

    mime_type, _ = mimetypes.guess_type(path.name)

    if not mime_type:
        mime_type = "image/jpeg"

    image_bytes = path.read_bytes()

    encoded = base64.b64encode(
        image_bytes
    ).decode("utf-8")

    return f"data:{mime_type};base64,{encoded}"


async def recognize_image(file_path: str) -> dict:
    if not OPENROUTER_API_KEY:
        raise RuntimeError(
            "OPENROUTER_API_KEY is not configured"
        )

    image_data_url = image_to_data_url(
        file_path
    )

    payload = {
        "model": OPENROUTER_MODEL,

        "messages": [
            {
                "role": "user",
                "content": [
                    {
                        "type": "text",
                        "text": PROMPT,
                    },
                    {
                        "type": "image_url",
                        "image_url": {
                            "url": image_data_url,
                        },
                    },
                ],
            }
        ],

        "reasoning": {
            "enabled": True,
        },
    }

    headers = {
        "Authorization": (
            f"Bearer {OPENROUTER_API_KEY}"
        ),
        "Content-Type": "application/json",
    }

    async with httpx.AsyncClient(
        timeout=120
    ) as client:

        response = await client.post(
            OPENROUTER_URL,
            headers=headers,
            json=payload,
        )

        response.raise_for_status()

        result = response.json()

    choices = result.get("choices", [])

    if not choices:
        raise RuntimeError(
            f"OpenRouter returned no choices: {result}"
        )

    message = choices[0].get("message", {})

    content = message.get("content", "")

    parsed = parse_llm_response(
        content
    )

    parsed["raw_response"] = content

    return parsed