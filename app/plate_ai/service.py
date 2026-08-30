import logging

from app.pricing.aggregator import aggregator

from app.config import ENABLE_REGION_FILTER

from app.pricing.region_groups import (
    is_supported_region,
)

from app.valuation.undervalued_detector import is_undervalued

logger = logging.getLogger(__name__)


def format_price(price: int) -> str:
    return f"{price:,} ₽".replace(",", " ")


def format_offers(
    number: str,
    offers: list,
) -> str:

    if not offers:
        return "❌ Не найден на сайте"

    blocks = []

    for offer in offers:

        lines = [
            f"🚘 {offer.number or number}",
        ]

        if offer.price is not None:
            lines.append(
                f"💵 {format_price(offer.price)}"
            )
        else:
            lines.append(
                "💵 Цена не указана"
            )

        if offer.url:
            lines.append(
                f"🔗 {offer.url}"
            )

        blocks.append(
            "\n".join(lines)
        )

    return "\n\n".join(blocks)


def build_stats_block(
    mask: str,
    stats: dict,
    valuation: dict | None,
) -> str:

    lines = [mask]

    median_line = (
        f"Медиана: {format_price(stats['median'])}"
    )

    if valuation:
        median_line += (
            f"   {valuation['icon']} {valuation['diff']}%"
        )

    lines.append(median_line)
    lines.append(f"Мин: {format_price(stats['min'])}")
    lines.append(f"Макс: {format_price(stats['max'])}")

    return "\n".join(lines)


async def build_number_message(
    number: str,
    price: int,
    source: str,
) -> str | None:
    """
    Строит полное сообщение для одного номера с уже
    известной ценой (цена приходит от plate-ai /list-plates).

    Возвращает None, если номер отфильтрован:
    регион не поддерживается, либо цена не ниже рынка.
    """

    if (
        ENABLE_REGION_FILTER
        and not is_supported_region(number)
    ):

        logger.info(
            "Skip unsupported region: %s",
            number,
        )

        return None

    header = (
        f"🚘 {number}\n"
        f"💰 {format_price(price)}\n"
        f"📢 {source}"
    )

    try:

        result = await aggregator.search(
            number
        )

        # Если source сам является ссылкой на конкретное
        # объявление (например мониторинг autonomera777),
        # это же объявление может найтись среди "аналогов" —
        # убираем self-match, чтобы не дублировать его в сообщении.
        result.offers = [
            offer
            for offer in result.offers
            if offer.url != source
        ]

        stats = await aggregator.get_digit_statistics(
            number
        )

        letter_stats = (
            await aggregator.get_letter_statistics(
                number
            )
        )

        is_good, valuation = is_undervalued(
            price,
            stats,
            letter_stats,
        )

        if not is_good:

            logger.info(
                "Filtered number %s. Price=%s",
                number,
                price,
            )

            return None

        parts = [
            header,
            format_offers(number, result.offers),
        ]

        stats_parts = []

        if stats:

            stats_parts.append(
                build_stats_block(
                    mask=f"*{stats['digits']}**",
                    stats=stats,
                    valuation=valuation.get("digit"),
                )
            )

        if letter_stats:

            letters = letter_stats["letters"]

            letter_mask = (
                f"{letters[0]}***{letters[1]}{letters[2]}"
            )

            stats_parts.append(
                build_stats_block(
                    mask=letter_mask,
                    stats=letter_stats,
                    valuation=valuation.get("letter"),
                )
            )

        message = "\n\n".join(parts)

        if stats_parts:
            message += "\n\n" + "\n\n".join(stats_parts)

        return message

    except Exception:

        logger.exception(
            "Error searching number: %s",
            number,
        )

        return (
            f"{header}\n\n"
            "❌ Не найден на сайте"
        )
