import logging

from fastapi import FastAPI, HTTPException

from app.basenum.client import BasenumClient
from app.basenum.schemas import EstimateRequest, EstimateResponse

logging.basicConfig(
    level=logging.INFO,
)

logger = logging.getLogger(__name__)

app = FastAPI(
    title="Basenum API",
    version="1.0.0",
)

client = BasenumClient()


@app.get("/health")
async def health():

    return {
        "status": "ok",
        "service": "basenum",
    }


@app.post(
    "/estimate",
    response_model=EstimateResponse,
)
async def estimate(request: EstimateRequest):

    number = request.number.strip().upper()

    try:

        price = await client.estimate(number)

        return EstimateResponse(
            number=number,
            price=price,
        )

    except Exception as exc:

        logger.exception(
            "Basenum estimate failed: %s",
            number,
        )

        raise HTTPException(
            status_code=502,
            detail="Basenum estimate failed",
        ) from exc
