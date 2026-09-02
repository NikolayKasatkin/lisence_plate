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
    region2: str = ""


class BrowseRequest(BaseModel):
    region2: str = "2_4"
    page: int = 0


class BrowseCachedRequest(BaseModel):
    limit: int = 240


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
            region2=request.region2,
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


@app.post("/browse-cached")
async def browse_cached(request: BrowseCachedRequest):
    """
    То же самое по смыслу, что /browse-new (широкая выборка
    Москва/область для similarity), но БЕЗ похода на сайт — читает
    последнюю известную цену на номер из уже накопленной истории
    (specnomer.price_history), которую и так постоянно пополняют
    монитор новых объявлений и любые другие запросы к этому сервису.
    Используется app/similarity/client.py вместо постраничного
    /browse-new, чтобы не грузить specnomer.org повторно одним и тем
    же трафиком.
    """

    try:

        results = repository.get_broad_sample(limit=request.limit)

        return {
            "count": len(results),
            "results": results,
        }

    except Exception as e:

        raise HTTPException(
            status_code=500,
            detail=str(e),
        )


@app.post("/browse-new")
async def browse_new(request: BrowseRequest):
    """
    Лента последних объявлений по региону, без фильтра
    по конкретному номеру — используется монитором новых
    объявлений (app/specnomer_monitor.py).
    """

    try:

        results = await client.browse_new(
            region2=request.region2,
            page=request.page,
        )

        if results:
            repository.save_results(results)

        return {
            "count": len(results),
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