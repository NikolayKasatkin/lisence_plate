import logging

import httpx

from app.pricing.aggregator import aggregator

from app.config import BASENUM_API_URL, ENABLE_REGION_FILTER, MIN_POST_PRICE

from app.pricing.region_groups import (
    is_allowed_region,
    is_supported_region,
)

from app.similarity.ensemble import ensemble_estimate_and_percentile

from app.valuation.undervalued_detector import is_undervalued, price_valuation_icon

# Комбинация "по одной метрике переплата, по другой ровно рынок,
# нигде не дешевле" — сигнал слишком слабый, чтобы стоило показывать
# (is_undervalued пропускает это, если ratio по другой метрике всё
# же >= порога — см. app/valuation/undervalued_detector.py).
_MIXED_SIGNAL_ICONS = {"🔴", "⚪"}

logger = logging.getLogger(__name__)


def format_price(price: int) -> str:
    return f"{price:,} ₽".replace(",", " ")


def format_rub(price: int) -> str:
    return f"{price:,} руб".replace(",", " ")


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

        digit_icon = (valuation.get("digit") or {}).get("icon")
        letter_icon = (valuation.get("letter") or {}).get("icon")

        if (
            digit_icon
            and letter_icon
            and {digit_icon, letter_icon} == _MIXED_SIGNAL_ICONS
        ):

            logger.info(
                "Filtered number %s: mixed red/white signal (digit=%s, letter=%s)",
                number,
                digit_icon,
                letter_icon,
            )

            return None

        parts = [
            header,
            format_offers(number, price, result.offers),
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

        # Отдельный try/except: сбой поиска похожих (сеть/OLS/Ridge/
        # бустинг) не должен убивать всё сообщение — просто не будет
        # этого блока (см. внешний except ниже, который иначе съел бы
        # уже готовый message целиком).
        try:

            ensemble = await ensemble_estimate_and_percentile(
                number,
                price,
                digit_stats=stats,
                letter_stats=letter_stats,
            )

            if ensemble["ensemble_price"] is not None:

                market_valuation = price_valuation_icon(
                    price, ensemble["ensemble_price"]
                )

                ensemble_lines = [
                    f"Рынок: {format_price(ensemble['ensemble_price'])}"
                    f"   {market_valuation['icon']} {market_valuation['diff']}%"
                ]

                if ensemble["percentile"] is not None:

                    percentile = ensemble["percentile"]

                    if percentile > 50:
                        percentile_icon = "🟢"
                    elif percentile < 50:
                        percentile_icon = "🔴"
                    else:
                        percentile_icon = "⚪"

                    ensemble_lines.append(
                        f"Дешевле {percentile}% номеров   {percentile_icon}"
                    )

                stats_parts.append("\n".join(ensemble_lines))

        except Exception:

            logger.exception(
                "Ensemble estimate failed: %s",
                number,
            )

        # Отдельный try/except по той же причине, что и ensemble выше:
        # basenum.ru — сторонний сайт, недоступность не должна ронять
        # уже собранное сообщение.
        try:

            async with httpx.AsyncClient(timeout=30) as http_client:

                basenum_response = await http_client.post(
                    f"{BASENUM_API_URL}/estimate",
                    json={"number": number},
                )

                basenum_response.raise_for_status()

                basenum_price = basenum_response.json().get("price")

            if basenum_price is not None:

                basenum_valuation = price_valuation_icon(
                    price, basenum_price
                )

                stats_parts.append(
                    f"Basenum рынок: {format_rub(basenum_price)}"
                    f"   {basenum_valuation['icon']} {basenum_valuation['diff']}%"
                )

        except Exception:

            logger.exception(
                "Basenum estimate failed: %s",
                number,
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
