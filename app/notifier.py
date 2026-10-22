import html
import json
import re
from pathlib import Path

import httpx

from app.config import BOT_TOKEN, TARGET_CHAT_ID


def convert_telegram_links(text: str) -> str:
    """
    Преобразует Telegram Markdown-ссылки:

        [Николай](tg://user?id=1367380885)

    в HTML:

        <a href="tg://user?id=1367380885">Николай</a>

    Также превращает обычные http/https ссылки
    в кликабельные HTML-ссылки.
    """

    if not text:
        return ""

    # Сначала экранируем HTML.
    text = html.escape(text, quote=False)

    # ---------------------------------------------------------
    # Telegram user links
    # ---------------------------------------------------------

    text = re.sub(
        r"\[([^\]]+)\]\((tg://user\?id=\d+)\)",
        r'<a href="\2">\1</a>',
        text,
    )

    # ---------------------------------------------------------
    # Обычные URL
    # ---------------------------------------------------------

    text = re.sub(
        r'(?<!["=])(https?://[^\s<]+)',
        r'<a href="\1">\1</a>',
        text,
    )

    return text


def normalize_footer(
    footer: str | list[str] | None,
) -> str:
    """
    Приводит footer к одной строке.

    Поддерживает:

        footer="Номер: А777АА777"

    и:

        footer=[
            "Номер: А777АА777\nЦена: 400 000 ₽",
            "Номер: В123ВС77\nЦена: 1 500 000 ₽",
        ]
    """

    if not footer:
        return ""

    # Один footer
    if isinstance(footer, str):
        return footer.strip()

    # Несколько footer
    if isinstance(footer, (list, tuple)):

        parts = []

        for item in footer:

            if not item:
                continue

            item = str(item).strip()

            if item:
                parts.append(item)

        return "\n\n".join(parts)

    return str(footer).strip()


def build_text(
    source: str,
    text: str,
    footer: str | list[str] | None = None,
) -> str:
    """
    Формирует итоговый текст сообщения.

    footer может быть:
        str
    или
        list[str]

    Это позволяет отправлять информацию
    сразу по нескольким номерам.
    """

    source = html.escape(
        source,
        quote=True,
    )

    text = convert_telegram_links(
        text or ""
    )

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

    # ---------------------------------------------------------
    # Footer
    # ---------------------------------------------------------

    footer_text = normalize_footer(
        footer
    )

    if footer_text:

        result += (
            "\n\n"
            "━━━━━━━━━━━━━━\n"
            f"{convert_telegram_links(footer_text)}"
        )

    return result


async def send_text(text: str):
    """
    Отправка готового текста сообщения в Telegram.

    Текст уже полностью сформирован вызывающей стороной (см.
    app/plate_ai/service.py::build_number_message) и содержит
    настоящий HTML (<blockquote expandable> для сворачиваемых
    деталей) — все внешние/непредсказуемые куски (ссылки) уже
    экранированы там же, parse_mode здесь обязателен.
    """

    async with httpx.AsyncClient(
        timeout=120
    ) as client:

        response = await client.post(
            f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage",
            data={
                "chat_id": str(TARGET_CHAT_ID),
                "text": text,
                "parse_mode": "HTML",
                "disable_web_page_preview": "true",
            },
        )

        response.raise_for_status()


async def send_media(
    source: str,
    text: str,
    media,
    footer: str | list[str] | None = None,
):
    """
    Отправка фотографий/медиа.

    media:

        [
            ("/app/storage/files/1.jpg", "photo"),
            ("/app/storage/files/2.jpg", "photo"),
        ]

    footer может содержать результаты
    по нескольким номерам.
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

    async with httpx.AsyncClient(
        timeout=120
    ) as client:

        # =====================================================
        # ОДНА ФОТОГРАФИЯ
        # =====================================================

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

        # =====================================================
        # НЕСКОЛЬКО ФОТОГРАФИЙ
        # =====================================================

        elif len(photos) > 1:

            # Telegram разрешает максимум 10
            # фотографий в одном media group.
            for start in range(
                0,
                len(photos),
                10,
            ):

                chunk = photos[
                    start:start + 10
                ]

                media_group = []
                files = {}
                opened_files = []

                try:

                    for index, path in enumerate(
                        chunk
                    ):

                        field_name = (
                            f"photo{index}"
                        )

                        file = open(
                            path,
                            "rb",
                        )

                        opened_files.append(
                            file
                        )

                        item = {
                            "type": "photo",
                            "media": (
                                f"attach://{field_name}"
                            ),
                        }

                        # Текст только у первой
                        # фотографии первой группы.
                        if (
                            start == 0
                            and index == 0
                        ):

                            item["caption"] = (
                                body[:1024]
                            )

                            item["parse_mode"] = (
                                "HTML"
                            )

                        media_group.append(
                            item
                        )

                        files[field_name] = (
                            Path(path).name,
                            file,
                            "image/jpeg",
                        )

                    response = await client.post(
                        f"https://api.telegram.org/bot{BOT_TOKEN}/sendMediaGroup",
                        data={
                            "chat_id": str(
                                TARGET_CHAT_ID
                            ),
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

        # =====================================================
        # ОСТАЛЬНЫЕ ТИПЫ ФАЙЛОВ
        # =====================================================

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

            with open(
                path,
                "rb",
            ) as file:

                response = await client.post(
                    f"https://api.telegram.org/bot{BOT_TOKEN}/{endpoint}",
                    data={
                        "chat_id": str(
                            TARGET_CHAT_ID
                        ),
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