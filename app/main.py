import asyncio
import logging

from app.database import ensure_schema
from app.telegram_parser import start_telegram
from app.vk import start_vk

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)


async def main():
    ensure_schema()
    await asyncio.gather(start_telegram(), start_vk())


if __name__ == "__main__":
    asyncio.run(main())
