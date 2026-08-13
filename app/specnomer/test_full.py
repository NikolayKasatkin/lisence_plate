import asyncio

from app.specnomer.client import SpecnomerClient
from app.specnomer.repository import SpecnomerRepository


async def main():

    number = "А565*****"

    client = SpecnomerClient(
        timeout=30,
        request_delay=0.5,
    )

    repository = SpecnomerRepository()

    print()
    print("=" * 70)
    print(f"Поиск: {number}")
    print("=" * 70)

    try:

        results = await client.search(
            number,
            max_pages=3,
        )

        print(
            f"Получено объявлений: {len(results)}"
        )

        if not results:
            print("Ничего не найдено")
            return

        # Сохраняем в PostgreSQL
        repository.save_results(results)

        print()
        print("Данные сохранены в PostgreSQL")
        print()

        for item in results:

            print(
                f"Номер: {item.number}"
            )

            print(
                f"Цена: {item.price}"
            )

            print(
                f"Регион: {item.region}"
            )

            print(
                f"Продавец: {item.seller_name}"
            )

            print(
                f"Nick: {item.seller_nick}"
            )

            print(
                f"External ID: {item.external_id}"
            )

            print("-" * 50)

    except Exception as e:

        print(
            f"Ошибка: {type(e).__name__}: {e}"
        )


if __name__ == "__main__":
    asyncio.run(main())