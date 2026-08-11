import json
from pathlib import Path

import httpx

from app.config import BOT_TOKEN, TARGET_CHAT_ID

API_URL = f"https://api.telegram.org/bot{BOT_TOKEN}"


def _caption(source: str, text: str) -> str:
    if text:
        return f"📢 Источник: {source}\n\n{text}"
    return f"📢 Источник: {source}\n\nНовое сообщение"


async def send_text(source: str, text: str):
    async with httpx.AsyncClient(timeout=120) as client:
        response = await client.post(
            f"{API_URL}/sendMessage",
            data={"chat_id": str(TARGET_CHAT_ID), "text": _caption(source, text)},
        )
        response.raise_for_status()


async def send_media(source: str, text: str, media_items: list[tuple[str, str]]):
    """Send local files. Photos are grouped into Telegram albums (2-10)."""
    if not media_items:
        await send_text(source, text)
        return

    caption = _caption(source, text)
    photos = [(path, kind) for path, kind in media_items if kind == "photo"]
    others = [(path, kind) for path, kind in media_items if kind != "photo"]

    async with httpx.AsyncClient(timeout=180) as client:
        if photos:
            if len(photos) == 1:
                path, _ = photos[0]
                with open(path, "rb") as fh:
                    response = await client.post(
                        f"{API_URL}/sendPhoto",
                        data={
                            "chat_id": str(TARGET_CHAT_ID),
                            "caption": caption[:1024],
                        },
                        files={"photo": (Path(path).name, fh, "image/jpeg")},
                    )
                response.raise_for_status()
                if len(caption) > 1024:
                    await send_text(source, text)
            else:
                for start in range(0, len(photos), 10):
                    chunk = photos[start:start + 10]
                    opened = []
                    multipart = {}
                    media = []
                    try:
                        for idx, (path, _) in enumerate(chunk):
                            fh = open(path, "rb")
                            opened.append(fh)
                            attach = f"photo{idx}"
                            media_item = {
                                "type": "photo",
                                "media": f"attach://{attach}",
                            }
                            if start == 0 and idx == 0 and len(caption) <= 1024:
                                media_item["caption"] = caption
                            media.append(media_item)
                            multipart[attach] = (Path(path).name, fh, "image/jpeg")

                        response = await client.post(
                            f"{API_URL}/sendMediaGroup",
                            data={
                                "chat_id": str(TARGET_CHAT_ID),
                                "media": json.dumps(media, ensure_ascii=False),
                            },
                            files=multipart,
                        )
                        response.raise_for_status()
                    finally:
                        for fh in opened:
                            fh.close()

                if len(caption) > 1024:
                    await send_text(source, text)

        for path, kind in others:
            field = {"video": "video", "audio": "audio"}.get(kind, "document")
            with open(path, "rb") as fh:
                response = await client.post(
                    f"{API_URL}/send{field.capitalize()}",
                    data={
                        "chat_id": str(TARGET_CHAT_ID),
                        "caption": caption[:1024] if not photos else "",
                    },
                    files={field: (Path(path).name, fh)},
                )
            response.raise_for_status()
