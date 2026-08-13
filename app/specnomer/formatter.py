def format_specnomer_result(
    number: str,
    data: dict,
) -> str:

    if not data.get("recognized"):
        return (
            "Номер не распознан"
        )

    if not data.get("found"):
        return (
            f"Номер: {number}\n"
            f"Не найден на сайте"
        )

    results = data.get(
        "results",
        [],
    )

    if not results:
        return (
            f"Номер: {number}\n"
            f"Не найден на сайте"
        )

    lines = [
        f"Номер: {number}"
    ]

    for item in results:

        price = item.get("price")

        if price is not None:

            price_text = (
                f"{price:,}"
                .replace(",", " ")
                + " ₽"
            )

            lines.append(
                f"Цена: {price_text}"
            )

        source = item.get(
            "source",
            "specnomer.org",
        )

        lines.append(
            f"Источник: {source}"
        )

        # Чтобы несколько объявлений
        # не сливались друг с другом.
        if len(results) > 1:
            lines.append("")

    return "\n".join(lines)