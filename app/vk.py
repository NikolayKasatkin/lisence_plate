import logging
from pathlib import Path

import httpx

from app.config import (
    FILES_DIR,
    VK_CALLBACK_BASE_URL,
    VK_CONFIRMATION_CODES,
    VK_ENABLED,
    VK_GROUPS,
    VK_GROUP_SECRETS,
    VK_TOKEN,
)
from app.database import save_file, save_message
from app.notifier import send_media, send_text

logger = logging.getLogger(__name__)


def _largest_photo_url(photo):
    sizes = photo.get("sizes") or []
    if not sizes:
        return None
    return max(sizes, key=lambda x: (x.get("width", 0) * x.get("height", 0))).get("url")


async def _download(url: str, path: str):
    async with httpx.AsyncClient(timeout=180, follow_redirects=True) as client:
        response = await client.get(url)
        response.raise_for_status()
        Path(path).write_bytes(response.content)


def _attachment_media(attachment):
    if attachment.get("type") == "photo" and attachment.get("photo"):
        return _largest_photo_url(attachment["photo"]), "photo"
    return None, None


async def process_wall_post(event: dict):
    group_id = int(event.get("group_id", 0))
    if group_id not in VK_GROUPS:
        logger.info("Ignoring VK group %s: not in VK_GROUPS", group_id)
        return

    obj = event.get("object") or {}
    post_id = int(obj.get("id", 0))
    if not post_id:
        return

    text = obj.get("text") or ""
    source = f"VK group {group_id}"

    parent_id = save_message("vk", group_id, str(group_id), post_id, text or None)
    if parent_id is None:
        logger.info("Already processed VK post %s/%s", group_id, post_id)
        return

    media_items = []
    attachments = obj.get("attachments") or []
    directory = Path(FILES_DIR) / "vk" / str(group_id) / str(post_id)
    directory.mkdir(parents=True, exist_ok=True)

    order = 0
    for attachment in attachments:
        url, kind = _attachment_media(attachment)
        if not url:
            continue
        order += 1
        extension = ".jpg"
        path = directory / f"{order}{extension}"
        try:
            await _download(url, str(path))
        except Exception:
            logger.exception("Failed to download VK attachment: %s", url)
            continue

        link = "/" + str(path.relative_to("/app")).replace("\\", "/")
        save_file(parent_id, link, kind, order)
        media_items.append((str(path), kind))

    if media_items:
        await send_media(source, text, media_items)
    else:
        await send_text(source, text)


def callback_confirmation(group_id: int):
    return VK_CONFIRMATION_CODES.get(group_id)


def verify_secret(group_id: int, secret: str | None):
    expected = VK_GROUP_SECRETS.get(group_id)
    return not expected or expected == secret


def is_enabled():
    return VK_ENABLED and bool(VK_GROUPS)


def callback_info():
    return {
        "enabled": is_enabled(),
        "groups": sorted(VK_GROUPS),
        "callback_url": f"{VK_CALLBACK_BASE_URL.rstrip('/')}/vk/callback" if VK_CALLBACK_BASE_URL else "/vk/callback",
    }
