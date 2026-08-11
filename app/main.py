import asyncio
import logging

import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import PlainTextResponse

from app.config import VK_ENABLED, VK_GROUPS
from app.telegram_parser import start_telegram
from app.database import ensure_schema
from app.vk import callback_confirmation, callback_info, is_enabled, process_wall_post, verify_secret

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
logger = logging.getLogger(__name__)

app = FastAPI(title="Telegram + VK Parser")


@app.get("/health")
async def health():
    return {"status": "ok", "vk_enabled": is_enabled(), "vk_groups": sorted(VK_GROUPS)}


@app.get("/vk/info")
async def vk_info():
    return callback_info()


@app.post("/vk/callback", response_class=PlainTextResponse)
async def vk_callback(request: Request):
    event = await request.json()
    group_id = int(event.get("group_id", 0))
    event_type = event.get("type")
    secret = event.get("secret")

    logger.info("VK callback: type=%s group_id=%s", event_type, group_id)

    if group_id not in VK_GROUPS:
        return PlainTextResponse("ok")

    if not verify_secret(group_id, secret):
        logger.warning("Invalid VK secret for group %s", group_id)
        return PlainTextResponse("invalid secret", status_code=403)

    if event_type == "confirmation":
        code = callback_confirmation(group_id)
        if not code:
            return PlainTextResponse("confirmation code is not configured", status_code=500)
        return PlainTextResponse(code)

    if event_type == "wall_post_new":
        asyncio.create_task(process_wall_post(event))

    return PlainTextResponse("ok")


async def main():
    ensure_schema()
    tasks = [asyncio.create_task(start_telegram())]

    if VK_ENABLED:
        config = uvicorn.Config(app, host="0.0.0.0", port=8000, log_level="info")
        server = uvicorn.Server(config)
        tasks.append(asyncio.create_task(server.serve()))
        logger.info("VK Callback API enabled for groups: %s", sorted(VK_GROUPS))
    else:
        logger.info("VK Callback API disabled")

    await asyncio.gather(*tasks)


if __name__ == "__main__":
    asyncio.run(main())
