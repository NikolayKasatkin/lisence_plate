import html
import logging

from app.pricing.aggregator import aggregator

from app.config import ENABLE_REGION_FILTER, MIN_POST_PRICE

from app.pricing.region_groups import (
    get_region,
    is_allowed_region,
    is_supported_region,
)

from app.similarity.price_model_reference import predict_reference_price

from app.valuation.undervalued_detector import is_undervalued, price_valuation_icon

logger = logging.getLogger(__name__)


def format_price(price: int) -> str:
    return f"{price:,} ₽".replace(",", " ")


def format_offers(
    number: str,
    price: int,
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

            # Наша цена как post_price, цена похожего — как
            # market_price (та же логика, что и у Медиана/Рынок):
            # похожий дороже нас -> зелёный (мы дешевле рынка),
            # похожий дешевле нас -> красный.
            offer_valuation = price_valuation_icon(
                price, offer.price
            )

            lines.append(
                f"💵 {format_price(offer.price)}"
                f"   {offer_valuation['icon']} {offer_valuation['diff']}%"
            )
        else:
            lines.append(
                "💵 Цена не указана"
            )

        if offer.url:
            lines.append(
                f"🔗 {html.escape(offer.url)}"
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

    regions = stats.get("regions")

    mask_line = (
        f"{mask}{','.join(regions)}"
        if regions
        else mask
    )

    lines = [
        mask_line,
        f"Комбинаций: {stats['count']}",
    ]

    median_line = (
        f"Медиана: {format_price(stats['median'])}"
        f"  ({stats['median_number']})"
    )

    if valuation:
        median_line += (
            f"   {valuation['icon']} {valuation['diff']}%"
        )

    lines.append(median_line)

    lines.append(
        f"Мин: {format_price(stats['min'])}  ({stats['min_number']})"
    )
    lines.append(
        f"Макс: {format_price(stats['max'])}  ({stats['max_number']})"
    )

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

    if not is_allowed_region(number):

        logger.info(
            "Skip region not in ALLOWED_REGIONS: %s",
            number,
        )

        return None

    if price <= MIN_POST_PRICE:

        logger.info(
            "Skip low price: %s, price=%s",
            number,
            price,
        )

        return None

    # Регион 790 (область нового образца) — отдельно отсекаем даже
    # больше, чем обычный MIN_POST_PRICE: там регулярно попадаются
    # объявления дешевле 99 000 ₽, которые не представляют интереса.
    if get_region(number) == "790" and price < 99000:

        logger.info(
            "Skip region 790 below 99000: %s, price=%s",
            number,
            price,
        )

        return None

    header = (
        f"🚘 {number}\n"
        f"💰 {format_price(price)}\n"
        f"📢 {html.escape(source)}"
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

        # Фильтры "дешевле медианы"/"смешанный сигнал" убраны — бот
        # теперь отправляет сообщение по любому номеру, прошедшему
        # региональный/ценовой фильтр выше, независимо от того, как
        # цена поста соотносится с медианой. valuation всё равно
        # нужен ниже — только для раскраски 🟢/🔴/⚪ в блоках
        # Медиана/Цена, не для решения "отправлять или нет".
        _, valuation = is_undervalued(
            price,
            stats,
            letter_stats,
        )

        details_parts = []

        # Отдельный try/except: сбой референсной модели не должен
        # убивать всё сообщение — просто не будет этой строки (см.
        # внешний except ниже, который иначе съел бы уже готовый
        # message целиком).
        try:

            reference = predict_reference_price(number)

            if reference and reference.get("predicted_price") is not None:

                reference_valuation = price_valuation_icon(
                    price, reference["predicted_price"]
                )

                details_parts.append(
                    f"Рынок: {format_price(reference['predicted_price'])}"
                    f"   {reference_valuation['icon']} {reference_valuation['diff']}%"
                )

        except Exception:

            logger.exception(
                "Reference price model failed: %s",
                number,
            )

        details_parts.append(
            format_offers(number, price, result.offers)
        )

        if stats:

            details_parts.append(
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

            details_parts.append(
                build_stats_block(
                    mask=letter_mask,
                    stats=letter_stats,
                    valuation=valuation.get("letter"),
                )
            )

        message = header

        details = "\n\n".join(details_parts)

        if details:
            message += (
                f"\n\n<blockquote expandable>{details}</blockquote>"
            )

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
