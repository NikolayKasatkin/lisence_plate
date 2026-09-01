import asyncio
import logging
import shutil
import tempfile
from pathlib import Path
import html
import re

from telethon import TelegramClient, events

from app.config import (
    API_HASH,
    API_ID,
    ALBUM_WAIT_SECONDS,
    CHANNELS,
)

from app.database import save_message

from app.notifier import send_text

from app.plate_ai.service import build_number_message
from app.plate_ai.client import list_plates

logger = logging.getLogger(__name__)

client = TelegramClient("/app/session/user_session", API_ID, API_HASH)
album_buffer = {}
album_tasks = {}


def media_type(message):
    if message.photo:
        return "photo"
    if message.video:
        return "video"
    if message.document:
        return "document"
    if message.audio:
        return "audio"
    return "file"


async def process_single_message(message, chat):
    channel_id = chat.id
    username = getattr(chat, "username", None)

    source = (
        f"https://t.me/{username}/{message.id}"
        if username
        else getattr(chat, "title", str(channel_id))
    )

    parent_id = save_message(
        "telegram",
        channel_id,
        username,
        message.id,
        message.text or None,
    )

    if parent_id is None:
        logger.info(
            "Already processed: %s/%s",
            channel_id,
            message.id,
        )
        return

    media_items = []
    temp_dir = None

    # Скачиваем и распознаём только фото (единственное, что участвует
    # в list_plates) — видео/документы/аудио не нужны вообще, не
    # скачиваем их.
    if message.media and media_type(message) == "photo":

        # Фото нужно только на время распознавания номера/цены
        # (list_plates отправляет его в plate-ai) — постоянно не
        # храним, во временную папку и удаляем сразу после.
        temp_dir = tempfile.mkdtemp(prefix="plate_photo_")

        path = await client.download_media(
            message,
            file=temp_dir,
        )

        if path:
            media_items.append(
                (path, "photo")
            )

    text = message.text or ""

    try:
        plates = await list_plates(
            text,
            media_items,
        )
    finally:
        if temp_dir:
            shutil.rmtree(temp_dir, ignore_errors=True)

    plates = [
        plate
        for plate in plates
        if plate.get("price") is not None
    ]

    if not plates:
        logger.info(
            "No priced plates found: %s/%s",
            channel_id,
            message.id,
        )
        return

    for plate in plates:

        message_text = await build_number_message(
            plate["number"],
            plate["price"],
            source,
        )

        if message_text is None:
            continue

        await send_text(message_text)


async def process_album(key):
    await asyncio.sleep(ALBUM_WAIT_SECONDS)

    messages = album_buffer.pop(key, [])
    album_tasks.pop(key, None)

    if not messages:
        return

    unique = {
        m.id: m
        for m in messages
    }

    messages = sorted(
        unique.values(),
        key=lambda m: m.id,
    )

    chat = await client.get_entity(key[0])

    channel_id = chat.id
    username = getattr(
        chat,
        "username",
        None,
    )

    source = (
        f"https://t.me/{username}/{messages[0].id}"
        if username
        else getattr(
            chat,
            "title",
            str(channel_id),
        )
    )

    text_parts = [
        m.text.strip()
        for m in messages
        if m.text and m.text.strip()
    ]

    text = (
        "\n\n".join(
            dict.fromkeys(text_parts)
        )
        or ""
    )

    root = messages[0]

    parent_id = save_message(
        "telegram",
        channel_id,
        username,
        root.id,
        text or None,
    )

    if parent_id is None:
        logger.info(
            "Already processed album: %s/%s",
            channel_id,
            key[1],
        )
        return

    media_items = []
    temp_dir = None

    for order, message in enumerate(
        messages,
        start=1,
    ):
        # Скачиваем и распознаём только фото — см. process_single_message.
        if not message.media or media_type(message) != "photo":
            continue

        if temp_dir is None:
            temp_dir = tempfile.mkdtemp(prefix="plate_photo_")

        path = await client.download_media(
            message,
            file=str(Path(temp_dir) / str(order)),
        )

        if not path:
            continue

        media_items.append(
            (path, "photo")
        )

    try:
        plates = await list_plates(
            text,
            media_items,
        )
    finally:
        if temp_dir:
            shutil.rmtree(temp_dir, ignore_errors=True)

    plates = [
        plate
        for plate in plates
        if plate.get("price") is not None
    ]

    if not plates:
        logger.info(
            "No priced plates found in album: %s/%s",
            channel_id,
            root.id,
        )
        return

    for plate in plates:

        message_text = await build_number_message(
            plate["number"],
            plate["price"],
            source,
        )

        if message_text is None:
            continue

        await send_text(message_text)


@client.on(events.NewMessage(chats=CHANNELS))
async def new_message(event):
    try:
        message = event.message
        chat = await event.get_chat()
        if message.grouped_id:
            key = (chat.id, message.grouped_id)
            album_buffer.setdefault(key, []).append(message)
            if key not in album_tasks:
                album_tasks[key] = asyncio.create_task(process_album(key))
            return
        await process_single_message(message, chat)
    except Exception:
        logger.exception("Error processing Telegram message")


async def start_telegram():
    await client.start()
    me = await client.get_me()
    logger.info("Telegram connected as %s", me.username or me.first_name)
    logger.info("Monitoring Telegram channels: %s", CHANNELS)
    await client.run_until_disconnected()

