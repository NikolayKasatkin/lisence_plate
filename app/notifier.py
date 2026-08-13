import html
import json
from pathlib import Path

import httpx

from app.config import BOT_TOKEN, TARGET_CHAT_ID


def convert_telegram_links(text: str) -> str:
    """
    Преобразует Telegram-ссылки вида:

        [Имя](tg://user?id=123456)

    в HTML:

        <a href="tg://user?id=123456">Имя</a>

    Также сохраняет обычные http/https ссылки.
    """

    if not text:
        return ""

    # Сначала экранируем HTML.
    text = html.escape(text, quote=False)

    # Telegram user links:
    # [Николай](tg://user?id=1367380885)
    text = __import__("re").sub(
        r"\[([^\]]+)\]\((tg://user\?id=\d+)\)",
        r'<a href="\2">\1</a>',
        text,
    )

    # Обычные URL:
    # https://example.com
    text = __import__("re").sub(
        r'(?<!["=])(https?://[^\s<]+)',
        r'<a href="\1">\1</a>',
        text,
    )

    return text


def build_text(
    source: str,
    text: str,
    footer: str | None = None,
) -> str:
    """
    Формирует текст сообщения.

    source может быть:
        https://vk.ru/gosauto
        https://t.me/autonomeraa777

    footer используется для дополнительной информации,
    например результата поиска номера на Specnomer.
    """

    source = html.escape(source, quote=True)

    text = convert_telegram_links(text or "")

    if text:
        result = (
            f'📢 Источник: '
            f'<a href="{source}">{source}</a>\n\n'
            f"{text}"
        )
    else:
        result = (
            f'📢 Источник: '
            f'<a href="{source}">{source}</a>'
        )

    if footer:
        result += (
            "\n\n"
            "━━━━━━━━━━━━━━\n"
            f"{convert_telegram_links(footer)}"
        )

    return result


async def send_text(
    source: str,
    text: str,
    footer: str | None = None,
):
    """
    Отправка обычного сообщения в Telegram.
    """

    body = build_text(
        source,
        text,
        footer,
    )

    async with httpx.AsyncClient(timeout=120) as client:

        response = await client.post(
            f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage",
            data={
                "chat_id": str(TARGET_CHAT_ID),
                "text": body,
                "parse_mode": "HTML",
                "disable_web_page_preview": "true",
            },
        )

        response.raise_for_status()


async def send_media(
    source: str,
    text: str,
    media,
    footer: str | None = None,
):
    """
    Отправка фотографий/медиа.

    media:
        [
            ("/app/storage/files/...", "photo"),
            ("/app/storage/files/...", "photo"),
        ]

    Для нескольких фотографий используется sendMediaGroup.

    footer:
        Дополнительный текст внизу сообщения.
        Например:

        Номер: А777АА777
        Цена: 220 000 ₽
        Источник: specnomer.org
    """

    body = build_text(
        source,
        text,
        footer,
    )

    photos = [
        path
        for path, file_type in media
        if file_type == "photo"
    ]

    other_media = [
        (path, file_type)
        for path, file_type in media
        if file_type != "photo"
    ]

    async with httpx.AsyncClient(timeout=120) as client:

        # ---------------------------------------------------------
        # Одна фотография
        # ---------------------------------------------------------

        if len(photos) == 1:

            path = photos[0]

            with open(path, "rb") as photo:

                response = await client.post(
                    f"https://api.telegram.org/bot{BOT_TOKEN}/sendPhoto",
                    data={
                        "chat_id": str(TARGET_CHAT_ID),
                        "caption": body[:1024],
                        "parse_mode": "HTML",
                    },
                    files={
                        "photo": (
                            Path(path).name,
                            photo,
                            "image/jpeg",
                        )
                    },
                )

            response.raise_for_status()

        # ---------------------------------------------------------
        # Несколько фотографий
        # ---------------------------------------------------------

        elif len(photos) > 1:

            # Telegram разрешает максимум 10 элементов
            # в одном media group.
            for start in range(0, len(photos), 10):

                chunk = photos[start:start + 10]

                media_group = []
                files = {}
                opened_files = []

                try:

                    for index, path in enumerate(chunk):

                        field_name = f"photo{index}"

                        file = open(path, "rb")
                        opened_files.append(file)

                        item = {
                            "type": "photo",
                            "media": f"attach://{field_name}",
                        }

                        # Текст только у первой фотографии
                        # первой группы.
                        if start == 0 and index == 0:
                            item["caption"] = body[:1024]
                            item["parse_mode"] = "HTML"

                        media_group.append(item)

                        files[field_name] = (
                            Path(path).name,
                            file,
                            "image/jpeg",
                        )

                    response = await client.post(
                        f"https://api.telegram.org/bot{BOT_TOKEN}/sendMediaGroup",
                        data={
                            "chat_id": str(TARGET_CHAT_ID),
                            "media": json.dumps(
                                media_group,
                                ensure_ascii=False,
                            ),
                        },
                        files=files,
                    )

                    response.raise_for_status()

                finally:

                    for file in opened_files:
                        file.close()

        # ---------------------------------------------------------
        # Остальные типы файлов
        # ---------------------------------------------------------

        for path, file_type in other_media:

            if file_type == "video":
                endpoint = "sendVideo"
                field_name = "video"

            elif file_type == "audio":
                endpoint = "sendAudio"
                field_name = "audio"

            else:
                endpoint = "sendDocument"
                field_name = "document"

            with open(path, "rb") as file:

                response = await client.post(
                    f"https://api.telegram.org/bot{BOT_TOKEN}/{endpoint}",
                    data={
                        "chat_id": str(TARGET_CHAT_ID),
                        "caption": body[:1024],
                        "parse_mode": "HTML",
                    },
                    files={
                        field_name: (
                            Path(path).name,
                            file,
                            "application/octet-stream",
                        )
                    },
                )

            response.raise_for_status()