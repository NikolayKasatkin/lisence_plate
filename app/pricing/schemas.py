from dataclasses import dataclass


@dataclass
class PriceOffer:
    source: str
    number: str
    price: int | None
    url: str | None
    seller: str | None = None


@dataclass
class PriceResult:
    requested_number: str
    found: bool
    offers: list[PriceOffer]