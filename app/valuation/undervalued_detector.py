from app.config import (
    DIGIT_RATIO,
    LETTER_RATIO,
)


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

        ratio = (
            market_price / post_price
        )

        if ratio >= DIGIT_RATIO:
            is_good = True

        result["digit"] = {
            "icon": icon,
            "diff": int(abs(diff)),
            "raw_diff": diff,
        }

    if letter_stats:

        market_price = letter_stats["median"]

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

        ratio = (
            market_price / post_price
        )

        if ratio >= LETTER_RATIO:
            is_good = True

        result["letter"] = {
            "icon": icon,
            "diff": int(abs(diff)),
            "raw_diff": diff,
        }

    return (
        is_good,
        result,
    )