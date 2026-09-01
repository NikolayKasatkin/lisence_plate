from app.config import (
    DIGIT_RATIO,
    LETTER_RATIO,
)


def price_valuation_icon(post_price: float, market_price: float) -> dict:
    """
    Общая логика "🟢/🔴/⚪ + % отклонения от рынка" — используется
    и в is_undervalued (по digit/letter медианам), и в
    app/plate_ai/service.py (по ensemble_price).
    """

    diff = (
        (post_price - market_price)
        / market_price
    ) * 100

    if abs(diff) < 5:
        icon = "⚪"
    elif diff < 0:
        icon = "🟢"
    else:
        icon = "🔴"

    return {
        "icon": icon,
        "diff": int(abs(diff)),
        "raw_diff": diff,
    }


def is_undervalued(
    post_price: int,
    digit_stats: dict | None,
    letter_stats: dict | None,
):

    is_good = False

    result = {
        "digit": None,
        "letter": None,
    }

    if digit_stats:

        market_price = digit_stats["median"]

        valuation = price_valuation_icon(post_price, market_price)

        ratio = (
            market_price / post_price
        )

        if ratio >= DIGIT_RATIO:
            is_good = True

        result["digit"] = valuation

    if letter_stats:

        market_price = letter_stats["median"]

        valuation = price_valuation_icon(post_price, market_price)

        ratio = (
            market_price / post_price
        )

        if ratio >= LETTER_RATIO:
            is_good = True

        result["letter"] = valuation

    return (
        is_good,
        result,
    )
