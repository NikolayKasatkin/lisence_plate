import asyncio

from app.specnomer.api_client import SpecnomerAPIClient
from app.specnomer.formatter import format_specnomer_result


async def main():

    number = "А777АА777"

    client = SpecnomerAPIClient()

    try:

        data = await client.search(number)

        print("Ответ API:")
        print(data)

        print()
        print("=" * 60)
        print("Сообщение:")
        print("=" * 60)

        text = format_specnomer_result(
            number,
            data,
        )

        print(text)

    except Exception as e:

        print(
            f"Ошибка: {type(e).__name__}: {e}"
        )


if __name__ == "__main__":
    asyncio.run(main())