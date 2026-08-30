import base64
import json
import logging
import mimetypes
import re
from pathlib import Path

import httpx

from app.plate_ai.parser import parse_llm_response

from app.config import (
    OPENROUTER_URL,
    OPENROUTER_API_KEY,
    OPENROUTER_MODEL,
)

logger = logging.getLogger(__name__)


PROMPT = """
Проанализируй ВСЁ изображение.

Найди КАЖДЫЙ российский автомобильный государственный номер,
который виден на изображении.

Может быть несколько автомобилей и несколько номеров.

Форматы:

А000АА00
А000АА000

Допустимые буквы:

А, В, Е, К, М, Н, О, Р, С, Т, У, Х.

Для каждого найденного номера попробуй определить цену автомобиля,
если цена явно указана на изображении.

Игнорируй:
- пробег;
- год выпуска;
- VIN;
- телефоны;
- номера объявлений;
- номера домов;
- другие цифры.

ОЧЕНЬ ВАЖНО:

1. Просмотри всё изображение.
2. Не останавливайся после первого номера.
3. Верни ВСЕ уверенно распознанные номера.
4. Не придумывай номера.
5. Один номер только один раз.
6. Если цена неизвестна — price = null.

Верни ТОЛЬКО JSON.

Формат:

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

Если номеров нет:

{
  "numbers": []
}
"""


def image_to_data_url(file_path: str) -> str:
    path = Path(file_path)

    if not path.exists():
        raise FileNotFoundError(
            f"Image file not found: {file_path}"
        )

    mime_type, _ = mimetypes.guess_type(path.name)

    if not mime_type:
        mime_type = "image/jpeg"

    image_bytes = path.read_bytes()

    if not image_bytes:
        raise RuntimeError(
            f"Image file is empty: {file_path}"
        )

    encoded = base64.b64encode(
        image_bytes
    ).decode("utf-8")

    return f"data:{mime_type};base64,{encoded}"


async def recognize_image(file_path: str) -> dict:

    if not OPENROUTER_API_KEY:
        raise RuntimeError(
            "OPENROUTER_API_KEY is not configured"
        )

    logger.info(
        "Starting plate recognition: %s",
        file_path,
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

    try:

        async with httpx.AsyncClient(
            timeout=180
        ) as client:

            response = await client.post(
                OPENROUTER_URL,
                headers=headers,
                json=payload,
            )

        logger.info(
            "OpenRouter response status: %s",
            response.status_code,
        )

        # Очень важно:
        # выводим тело ошибки OpenRouter
        # вместо безликого 500.
        if response.status_code >= 400:

            logger.error(
                "OpenRouter error %s: %s",
                response.status_code,
                response.text[:5000],
            )

            response.raise_for_status()

        result = response.json()

    except httpx.HTTPStatusError:
        logger.exception(
            "OpenRouter HTTP error"
        )
        raise

    except httpx.RequestError:
        logger.exception(
            "OpenRouter network error"
        )
        raise

    except Exception:
        logger.exception(
            "OpenRouter request failed"
        )
        raise

    choices = result.get(
        "choices",
        []
    )

    if not choices:

        logger.error(
            "OpenRouter returned no choices: %s",
            json.dumps(
                result,
                ensure_ascii=False,
            )[:5000],
        )

        raise RuntimeError(
            "OpenRouter returned no choices"
        )

    message = choices[0].get(
        "message",
        {}
    )

    content = message.get(
        "content",
        ""
    )

    if not content:

        logger.error(
            "OpenRouter returned empty content: %s",
            json.dumps(
                result,
                ensure_ascii=False,
            )[:5000],
        )

        raise RuntimeError(
            "OpenRouter returned empty content"
        )

    logger.info(
        "OpenRouter raw response: %s",
        content,
    )

    try:

        parsed = parse_llm_response(
            content
        )

    except Exception:

        logger.exception(
            "Failed to parse LLM response: %s",
            content,
        )

        raise

    parsed["raw_response"] = content

    logger.info(
        "Plate recognition result: %s",
        parsed,
    )

    return parsed



TEXT_PRICE_PROMPT = """
Проанализируй ТЕКСТ объявления о продаже автомобильных номеров.

Найди КАЖДЫЙ российский государственный номер, упомянутый в тексте.

В тексте может быть несколько номеров, и у каждого может быть своя цена.

Форматы:

А000АА00
А000АА000

Допустимые буквы:

А, В, Е, К, М, Н, О, Р, С, Т, У, Х.

Для каждого номера постарайся определить относящуюся к нему цену.

На рынке красивых номеров часто пишут цену сокращённо:

1.2 -> 1 200 000
1,2 -> 1 200 000
1.5 -> 1 500 000

50 -> 50 000
300 -> 300 000
450 -> 450 000
999 -> 999 000

1000 -> 1 000 000
1500 -> 1 500 000

Если число целое (без точки/запятой) и меньше 1000
и выглядит как цена номера, считай что автор опустил
три нуля (50 -> 50 000, 300 -> 300 000, 1 -> 1 000).

Если число от 1000 до 9999 и выглядит как цена номера,
считай что автор опустил ещё три нуля.

Если число 10000 и больше — это уже полная цена,
ничего домножать не нужно (15000 -> 15 000, 150000 -> 150 000).

Если в числе есть точка или запятая (1.5, 1,2) —
это дробное количество миллионов (1.5 -> 1 500 000).

Игнорируй:
- пробег;
- год выпуска;
- VIN;
- телефоны;
- номера объявлений;
- номера домов;
- другие цифры, не относящиеся к цене номера.

ОЧЕНЬ ВАЖНО:

1. Просмотри весь текст.
2. Не останавливайся после первого номера.
3. Верни ВСЕ уверенно распознанные номера.
4. Не придумывай номера.
5. Один номер только один раз.
6. Если цена для номера неизвестна — price = null.

Верни ТОЛЬКО JSON.

Формат:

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

Если номеров нет:

{
  "numbers": []
}
"""


async def extract_plates_from_text(text: str) -> dict:

    if not OPENROUTER_API_KEY:
        raise RuntimeError(
            "OPENROUTER_API_KEY is not configured"
        )

    payload = {
        "model": OPENROUTER_MODEL,
        "messages": [
            {
                "role": "user",
                "content": TEXT_PRICE_PROMPT + "\n\n" + (text or ""),
            }
        ],
    }

    headers = {
        "Authorization": f"Bearer {OPENROUTER_API_KEY}",
        "Content-Type": "application/json",
    }

    async with httpx.AsyncClient(
        timeout=180,
    ) as client:

        response = await client.post(
            OPENROUTER_URL,
            headers=headers,
            json=payload,
        )

        response.raise_for_status()

        result = response.json()

    content = (
        result["choices"][0]
        ["message"]["content"]
    )

    logger.info(
        "OpenRouter text plate extraction raw response: %s",
        content,
    )

    try:
        parsed = parse_llm_response(content)
    except Exception:
        logger.exception(
            "Failed to parse text plate extraction response: %s",
            content,
        )
        raise

    parsed["raw_response"] = content

    return parsed


PRICE_PROMPT = """
Извлеки цену продажи из текста объявления.

ВАЖНО:

На рынке красивых номеров часто пишут цену сокращённо.

Примеры:

1.2 -> 1 200 000
1,2 -> 1 200 000
1.5 -> 1 500 000

50 -> 50 000
300 -> 300 000
450 -> 450 000
999 -> 999 000

1000 -> 1 000 000
1500 -> 1 500 000

Если число целое (без точки/запятой) и меньше 1000
и выглядит как цена номера, считай что автор опустил
три нуля (50 -> 50 000, 300 -> 300 000, 1 -> 1 000).

Если число от 1000 до 9999
и выглядит как цена номера,
считай что автор опустил ещё три нуля.

Если число 10000 и больше — это уже полная цена,
ничего домножать не нужно (15000 -> 15 000, 150000 -> 150 000).

Если в числе есть точка или запятая (1.5, 1,2) —
это дробное количество миллионов (1.5 -> 1 500 000).

Игнорируй:

- телефоны
- пробег
- год выпуска
- VIN
- номера объявлений
- госномера автомобилей

Верни только JSON.

Примеры:

Текст:
"А777АА99 300"

Ответ:
{
  "price": 300000
}

Текст:
"А777АА99 50"

Ответ:
{
  "price": 50000
}

Текст:
"А777АА99 15000"

Ответ:
{
  "price": 15000
}

Текст:
"А777АА99 1.5"

Ответ:
{
  "price": 1500000
}

Текст:
"А777АА99 за 2 млн"

Ответ:
{
  "price": 2000000
}

Если цена не найдена:

{
  "price": null
}
"""

async def extract_price_from_text(
    text: str,
) -> int | None:

    payload = {
        "model": OPENROUTER_MODEL,
        "messages": [
            {
                "role": "user",
                "content": PRICE_PROMPT + "\n\n" + text,
            }
        ],
    }

    headers = {
        "Authorization": f"Bearer {OPENROUTER_API_KEY}",
        "Content-Type": "application/json",
    }

    async with httpx.AsyncClient(
        timeout=60,
    ) as client:

        response = await client.post(
            OPENROUTER_URL,
            headers=headers,
            json=payload,
        )

        response.raise_for_status()

        result = response.json()

    content = (
        result["choices"][0]
        ["message"]["content"]
    )

    try:

        content = content.strip()

        content = re.sub(
            r"^```json",
            "",
            content,
            flags=re.I,
        )

        content = re.sub(
            r"```$",
            "",
            content,
        )

        content = content.strip()

        data = json.loads(content)

        return data.get("price")

    except Exception:

        logger.exception(
            "Failed to parse price. Content=%s",
            content,
        )

        return None