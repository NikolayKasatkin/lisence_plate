from pydantic import BaseModel


class EstimateRequest(BaseModel):
    number: str


class EstimateResponse(BaseModel):
    number: str
    price: int | None
