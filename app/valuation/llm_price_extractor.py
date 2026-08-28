import httpx

import logging

from app.config import (
    PLATE_AI_URL,
)

logger = logging.getLogger(__name__)

async def extract_price_llm(
    text: str,
) -> int | None:

    try:

        timeout = httpx.Timeout(
            connect=5,
            read=180,
            write=5,
            pool=5,
        )

        async with httpx.AsyncClient(
            timeout=timeout,
        ) as client:

            response = await client.post(
                f"{PLATE_AI_URL}/extract-price",
                json={
                    "text": text,
                },
            )

            response.raise_for_status()

            data = response.json()

            logger.info(
                "LLM price response: %s",
                data,
            )

            return data.get(
                "price"
            )

    except Exception:

        logger.exception(
            "LLM price extraction failed"
        )

        return None