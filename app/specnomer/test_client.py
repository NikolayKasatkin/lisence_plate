import asyncio

from app.specnomer.client import SpecnomerClient


async def main():

    client = SpecnomerClient()

    numbers = [
        "А777АА777",
        "А777**",
    ]

    for number in numbers:

        print()
        print("=" * 60)
        print(f"ПОИСК: {number}")
        print("=" * 60)

        try:

            results = await client.search(
                number,
                max_pages=3,
            )

            if not results:
                print("Ничего не найдено")
                continue

            for item in results:

                print(
                    f"Номер:   {item.number}"
                )

                print(
                    f"Цена:    {item.price}"
                )

                print(
                    f"Регион:  {item.region}"
                )

                print(
                    f"Продавец: {item.seller_name}"
                )

                print(
                    f"Nick:    {item.seller_nick}"
                )

                print(
                    f"ID:      {item.external_id}"
                )

                print(
                    f"Дата:    {item.date}"
                )

                print("-" * 40)

        except Exception as e:

            print(
                f"Ошибка: {type(e).__name__}: {e}"
            )


if __name__ == "__main__":
    asyncio.run(main())