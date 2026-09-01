import asyncio
import logging
import shutil
import tempfile
from pathlib import Path
from urllib.parse import urlparse

import httpx

from app.config import (
    VK_ENABLED,
    VK_GROUPS,
    VK_POLL_INTERVAL,
    VK_TOKEN,
)

from app.database import save_message

from app.notifier import send_text

from app.plate_ai.service import build_number_message
from app.plate_ai.client import list_plates

logger = logging.getLogger(__name__)

API_URL = "https://api.vk.com/method"
API_VERSION = "5.199"


class VKParser:
    def __init__(self):
        self.client = httpx.AsyncClient(timeout=30)
        self.groups: dict[str, int] = {}
        self.last_ids: dict[int, int] = {}

    async def api(self, method: str, **params):
        params.update({"access_token": VK_TOKEN, "v": API_VERSION})
        response = await self.client.get(f"{API_URL}/{method}", params=params)
        response.raise_for_status()
        payload = response.json()
        if "error" in payload:
            error = payload["error"]
            raise RuntimeError(
                f"VK API {error.get('error_code')}: {error.get('error_msg')}"
            )
        return payload["response"]

    async def resolve_groups(self):
        if not VK_GROUPS:
            logger.warning("VK_GROUPS is empty")
            return

        for value in VK_GROUPS:
            try:
                response = await self.api("groups.getById", group_id=value)
                groups = response.get("groups", [])
                if not groups:
                    logger.error("VK group not found: %s", value)
                    continue
                group = groups[0]
                group_id = int(group["id"])
                name = group.get("screen_name") or value
                self.groups[name] = group_id
                logger.info("VK group: %s (id=%s)", name, group_id)
            except Exception:
                logger.exception("Cannot resolve VK group: %s", value)

    async def latest_posts(self, group_id: int, count: int = 20):
        response = await self.api(
            "wall.get",
            owner_id=-abs(group_id),
            count=count,
            filter="owner",
        )
        return response.get("items", [])

    @staticmethod
    def best_photo_url(attachment):
        if attachment.get("type") != "photo":
            return None
        sizes = attachment.get("photo", {}).get("sizes", [])
        if not sizes:
            return None
        best = max(sizes, key=lambda s: (s.get("width", 0), s.get("height", 0)))
        return best.get("url")

    async def download_photos(
        self,
        post: dict,
        group_id: int,
        post_id: int,
    ):
        # Фото нужно только на время распознавания номера/цены
        # (list_plates отправляет его в plate-ai) — постоянно не
        # храним, во временную папку, вызывающий код удаляет её
        # сразу после (см. process_post).
        directory = Path(tempfile.mkdtemp(prefix="vk_photo_"))

        result = []

        order = 0

        for attachment in post.get("attachments", []):

            url = self.best_photo_url(attachment)

            if not url:
                continue

            order += 1

            try:
                suffix = (
                    Path(
                        urlparse(url).path
                    ).suffix
                    or ".jpg"
                )

                path = (
                    directory
                    / f"{order}{suffix}"
                )

                response = await self.client.get(
                    url,
                    follow_redirects=True,
                )

                if response.status_code != 200:
                    logger.warning(
                        "VK photo download failed: "
                        "%s, status=%s, post=%s/%s",
                        url,
                        response.status_code,
                        group_id,
                        post_id,
                    )
                    continue

                if not response.content:
                    logger.warning(
                        "VK photo is empty: %s",
                        url,
                    )
                    continue

                path.write_bytes(
                    response.content
                )

                result.append(
                    (
                        str(path),
                        "photo",
                    )
                )

                logger.info(
                    "VK photo downloaded: %s",
                    path,
                )

            except Exception:
                logger.exception(
                    "Failed to download VK photo: "
                    "post=%s/%s url=%s",
                    group_id,
                    post_id,
                    url,
                )

                # ВАЖНО:
                # ошибка одной фотографии
                # не останавливает обработку
                # остальных фотографий.
                continue

        return result

    async def process_post(
        self,
        group_name: str,
        group_id: int,
        post: dict,
    ):
        post_id = int(post["id"])
        text = post.get("text") or ""

        db_id = save_message(
            "vk",
            group_id,
            group_name,
            post_id,
            text or None,
        )

        if db_id is None:
            return

        try:
            media = await self.download_photos(
                post,
                group_id,
                post_id,
            )
        except Exception:
            logger.exception(
                "VK media processing failed: %s/%s",
                group_id,
                post_id,
            )

            media = []

        # ---------------------------------------------------------
        # Распознавание ВСЕХ номеров и цен
        # из текста + фотографий
        # ---------------------------------------------------------

        try:
            plates = await list_plates(
                text,
                media,
            )
        finally:
            if media:
                shutil.rmtree(
                    Path(media[0][0]).parent,
                    ignore_errors=True,
                )

        plates = [
            plate
            for plate in plates
            if plate.get("price") is not None
        ]

        if not plates:
            logger.info(
                "No priced plates found: %s/%s",
                group_name,
                post_id,
            )
            return

        # ---------------------------------------------------------
        # Ссылка на конкретный пост VK
        # ---------------------------------------------------------

        source = (
            f"https://vk.ru/{group_name}"
            f"?w=wall-{abs(group_id)}_{post_id}"
        )

        # ---------------------------------------------------------
        # Отправка: отдельное сообщение на каждый номер
        # ---------------------------------------------------------

        for plate in plates:

            message_text = await build_number_message(
                plate["number"],
                plate["price"],
                source,
            )

            if message_text is None:
                continue

            await send_text(message_text)

        logger.info(
            "VK post processed: %s/%s",
            group_name,
            post_id,
        )
        
    async def poll_group(self, group_name: str, group_id: int):
        posts = await self.latest_posts(group_id)
        if not posts:
            return

        posts.sort(key=lambda x: int(x["id"]))
        latest_id = int(posts[-1]["id"])

        if group_id not in self.last_ids:
            # Do not dump the existing wall on first startup.
            self.last_ids[group_id] = latest_id
            logger.info(
                "VK initial position: %s post_id=%s",
                group_name,
                latest_id,
            )
            return

        last_id = self.last_ids[group_id]
        new_posts = [p for p in posts if int(p["id"]) > last_id]

        for post in new_posts:
            await self.process_post(group_name, group_id, post)
            self.last_ids[group_id] = int(post["id"])

    async def run(self):
        if not VK_ENABLED:
            logger.info("VK parser disabled")
            return
        if not VK_TOKEN:
            logger.error("VK_ENABLED=true but VK_TOKEN is empty")
            return

        await self.resolve_groups()
        if not self.groups:
            logger.error("No VK groups resolved")
            return

        logger.info(
            "VK polling started: groups=%s interval=%ss",
            list(self.groups.keys()), VK_POLL_INTERVAL,
        )

        try:
            while True:
                for group_name, group_id in self.groups.items():
                    try:
                        await self.poll_group(group_name, group_id)
                    except Exception:
                        logger.exception("VK polling failed for %s", group_name)
                await asyncio.sleep(VK_POLL_INTERVAL)
        finally:
            await self.client.aclose()


async def start_vk():
    await VKParser().run()
