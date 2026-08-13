from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

from app.specnomer.client import SpecnomerClient
from app.specnomer.repository import SpecnomerRepository


app = FastAPI(
    title="Specnomer Service",
    version="1.0.0",
)


class SearchRequest(BaseModel):
    number: str


client = SpecnomerClient(
    timeout=30,
    request_delay=0.5,
)

repository = SpecnomerRepository()


@app.get("/health")
async def health():
    return {
        "status": "ok"
    }


@app.post("/search")
async def search(request: SearchRequest):

    number = client.normalize_number(
        request.number
    )

    if not number:
        return {
            "recognized": False,
            "found": False,
            "number": None,
            "results": [],
        }

    try:

        results = await client.search(
            number,
            max_pages=10,
        )

        if results:
            repository.save_results(results)

        return {
            "recognized": True,
            "found": bool(results),
            "number": number,
            "results": [
                {
                    "external_id": item.external_id,
                    "number": item.number,
                    "price": item.price,
                    "region": item.region,
                    "seller_name": item.seller_name,
                    "seller_nick": item.seller_nick,
                    "date": item.date,
                    "source": item.source,
                    "source_url": item.source_url,
                }
                for item in results
            ],
        }

    except Exception as e:

        raise HTTPException(
            status_code=500,
            detail=str(e),
        )