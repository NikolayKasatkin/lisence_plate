import logging

from fastapi import FastAPI, HTTPException

from app.autonomera777.client import (
    Autonomera777Client,
)
from app.autonomera777.parser import (
    parse_response,
)
from app.autonomera777.repository import (
    get_broad_sample,
    get_or_create_search,
    init_db,
    save_offers,
    save_price_history,
)
from app.autonomera777.schemas import (
    Offer,
    SearchRequest,
    SearchResponse,
    SearchLettersRequest,
    BrowseRequest,
    BrowseResponse,
    BrowseCachedRequest,
)


logging.basicConfig(
    level=logging.INFO,
)

logger = logging.getLogger(
    __name__
)


app = FastAPI(
    title="Autonomera777 API",
    version="1.0.0",
)


client = Autonomera777Client()


@app.on_event("startup")
def startup():

    logger.info(
        "Initializing Autonomera777 database..."
    )

    init_db()

    logger.info(
        "Autonomera777 database initialized"
    )


@app.get("/health")
async def health():

    return {
        "status": "ok",
        "service": "autonomera777",
    }


@app.post(
    "/search",
    response_model=SearchResponse,
)
async def search(
    request: SearchRequest,
):

    number = (
        request.number
        .strip()
        .upper()
    )

    try:

        html = await client.search(
            number
        )

        offers = parse_response(
            html
        )

        search_id = get_or_create_search(
            number
        )

        save_offers(
            search_id,
            offers,
        )

        save_price_history(offers, city=request.city)

        result = [
            Offer(**offer)
            for offer in offers
        ]

        return SearchResponse(
            number=number,
            found=len(result) > 0,
            offers=result,
        )

    except ValueError as exc:

        raise HTTPException(
            status_code=400,
            detail=str(exc),
        )

    except Exception as exc:

        logger.exception(
            "Autonomera777 search failed"
        )

        raise HTTPException(
            status_code=502,
            detail=(
                "Autonomera777 request failed"
            ),
        ) from exc
    

@app.post("/search-digits")
async def search_digits(
    request: SearchRequest,
):

    digits = request.number

    html = await client.search_digits(
        digits,
        request.city,
    )

    offers = parse_response(
        html
    )

    save_price_history(offers, city=request.city)

    return {
        "digits": digits,
        "count": len(offers),
        "offers": offers,
    }

@app.post("/search-letters")
async def search_letters(
    request: SearchLettersRequest,
):

    html = await client.search_letters(
        request.letters,
        request.city,
    )

    offers = parse_response(
        html
    )

    save_price_history(offers, city=request.city)

    return {
        "letters": request.letters,
        "count": len(offers),
        "offers": offers,
    }


@app.post("/browse-cached")
async def browse_cached(request: BrowseCachedRequest):
    """
    То же самое по смыслу, что /browse-new (широкая выборка
    Москва/область для similarity), но БЕЗ похода на сайт — читает
    последнюю известную цену на номер из уже накопленной истории
    (autonomera777_listing), которую и так постоянно пополняют
    монитор новых объявлений (раз в 30 минут) и любые другие запросы
    к этому сервису (/search, /search-digits, /search-letters,
    /browse-new). Используется app/similarity/client.py вместо
    постраничного/по городам /browse-new, чтобы не грузить
    autonomera777.ru повторно одним и тем же трафиком.
    """

    try:

        offers = get_broad_sample(limit=request.limit)

        return {
            "count": len(offers),
            "offers": offers,
        }

    except Exception as exc:

        logger.exception("Autonomera777 browse-cached failed")

        raise HTTPException(
            status_code=502,
            detail="Autonomera777 browse-cached failed",
        ) from exc


@app.post(
    "/browse-new",
    response_model=BrowseResponse,
)
async def browse_new(
    request: BrowseRequest,
):
    """
    Лента последних объявлений по городу без фильтра
    по конкретному номеру — используется монитором новых
    объявлений (app/autonomera777_monitor.py).
    """

    try:

        html = await client.browse_new(
            request.city
        )

        offers = parse_response(
            html
        )

        save_price_history(offers, city=request.city)

        result = [
            Offer(**offer)
            for offer in offers
        ]

        return BrowseResponse(
            city=request.city,
            count=len(result),
            offers=result,
        )

    except Exception as exc:

        logger.exception(
            "Autonomera777 browse failed: city=%s",
            request.city,
        )

        raise HTTPException(
            status_code=502,
            detail="Autonomera777 browse failed",
        ) from exc

