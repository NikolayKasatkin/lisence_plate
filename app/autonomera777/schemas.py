from pydantic import BaseModel, Field


class SearchRequest(BaseModel):
    number: str = Field(
        ...,
        min_length=1,
        max_length=30,
    )
    city: str | None = None


class Offer(BaseModel):
    number: str
    price: int | None = None
    date: str | None = None
    seller: str | None = None
    url: str


class SearchResponse(BaseModel):
    number: str
    found: bool
    offers: list[Offer]


class SearchLettersRequest(BaseModel):
    letters: str
    city: str | None = None


class BrowseRequest(BaseModel):
    city: str


class BrowseCachedRequest(BaseModel):
    limit: int = 240


class BrowseResponse(BaseModel):
    city: str
    count: int
    offers: list[Offer]