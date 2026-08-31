import logging

from fastapi import HTTPException

from app.similarity import scoring_ridge
from app.similarity.client import fetch_candidates
from app.similarity.scoring import extract_features, similarity_score

logger = logging.getLogger(__name__)


def parse_price(value) -> int | None:

    if value is None:
        return None

    if isinstance(value, (int, float)):
        return int(value) if value > 0 else None

    digits = "".join(ch for ch in str(value) if ch.isdigit())

    return int(digits) if digits else None


async def find_similar(
    number: str,
    threshold: float,
) -> tuple[dict, list[dict]]:
    """
    Возвращает (source_features, кандидаты выше threshold),
    без сортировки/лимита — общая часть для /similar-ols,
    /evaluate-ols и app/similarity/ensemble.py.
    """

    source = extract_features(number)

    if not source:
        raise HTTPException(
            status_code=400,
            detail=f"Некорректный номер: {number}",
        )

    try:
        raw_candidates = await fetch_candidates(source)
    except Exception as exc:
        logger.exception("Similarity fetch failed: %s", number)
        raise HTTPException(
            status_code=502,
            detail="Не удалось получить кандидатов",
        ) from exc

    best_by_number: dict[str, dict] = {}

    for item in raw_candidates:

        candidate = extract_features(item.get("number"))

        if not candidate:
            continue

        if candidate["number"] == source["number"]:
            # Само объявление на этот же номер — не аналог.
            continue

        score = similarity_score(source, candidate)

        if score < threshold:
            continue

        price = parse_price(item.get("price"))

        existing = best_by_number.get(candidate["number"])

        if existing and existing["score"] >= score:
            continue

        best_by_number[candidate["number"]] = {
            "number": candidate["number"],
            "score": score,
            "price": price,
            "source": item.get("source", "specnomer.org"),
            "url": item.get("url") or item.get("source_url"),
        }

    return source, list(best_by_number.values())


async def find_similar_ridge(
    number: str,
    threshold: float,
) -> tuple[dict, list[dict]]:
    """
    То же самое, что find_similar, но веса из
    app/similarity/scoring_ridge.py (Ridge вместо OLS) — общая
    часть для /similar-ridge, /evaluate-ridge и
    app/similarity/ensemble.py.
    """

    source = scoring_ridge.extract_features(number)

    if not source:
        raise HTTPException(
            status_code=400,
            detail=f"Некорректный номер: {number}",
        )

    try:
        raw_candidates = await fetch_candidates(source)
    except Exception as exc:
        logger.exception("Similarity (ridge) fetch failed: %s", number)
        raise HTTPException(
            status_code=502,
            detail="Не удалось получить кандидатов",
        ) from exc

    best_by_number: dict[str, dict] = {}

    for item in raw_candidates:

        candidate = scoring_ridge.extract_features(item.get("number"))

        if not candidate:
            continue

        if candidate["number"] == source["number"]:
            continue

        score = scoring_ridge.similarity_score(source, candidate)

        if score is None:
            raise HTTPException(
                status_code=503,
                detail=(
                    "Ridge-веса похожести не обучены "
                    "(запустите app.scripts.train_similarity_weights_ridge)"
                ),
            )

        if score < threshold:
            continue

        price = parse_price(item.get("price"))

        existing = best_by_number.get(candidate["number"])

        if existing and existing["score"] >= score:
            continue

        best_by_number[candidate["number"]] = {
            "number": candidate["number"],
            "score": score,
            "price": price,
            "source": item.get("source", "specnomer.org"),
            "url": item.get("url") or item.get("source_url"),
        }

    return source, list(best_by_number.values())
