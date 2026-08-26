import json
import logging

import httpx


logger = logging.getLogger(__name__)


BASE_URL = "https://autonomera777.ru"
SEARCH_URL = (
    f"{BASE_URL}/ajax/get_numbers.php"
)


class Autonomera777Client:

    def __init__(
        self,
        timeout: float = 30,
    ):
        self.timeout = timeout

    @staticmethod
    def build_payload(number: str) -> dict:
        number = (
            number
            .upper()
            .replace(" ", "")
            .replace("-", "")
        )

        if len(number) < 6:
            raise ValueError(
                f"Invalid number: {number}"
            )

        return {
            "word1": number[0],

            "word2": number[4],
            "word3": number[5],

            "number1": number[1],
            "number2": number[2],
            "number3": number[3],
            "number4": "",

            # Не передаём регион.
            "code": "",

            "city": "",
            "catid": "",
            "type": "standart",
        }

    async def search(
        self,
        number: str,
    ) -> str:

        payload = self.build_payload(
            number
        )

        params = {
            "number": json.dumps(
                payload,
                ensure_ascii=False,
                separators=(",", ":"),
            )
        }

        headers = {
            "User-Agent": (
                "Mozilla/5.0 "
                "(Macintosh; Intel Mac OS X 10_15_7) "
                "AppleWebKit/537.36 "
                "(KHTML, like Gecko) "
                "Chrome/151.0 Safari/537.36"
            ),
            "Accept": (
                "text/html,application/xhtml+xml,"
                "application/xml;q=0.9,*/*;q=0.8"
            ),
            "Referer": BASE_URL + "/",
        }

        logger.info(
            "Autonomera777 search: %s",
            number,
        )

        async with httpx.AsyncClient(
            timeout=self.timeout,
            headers=headers,
            follow_redirects=True,
        ) as client:

            response = await client.get(
                SEARCH_URL,
                params=params,
            )

            response.raise_for_status()

            return response.text

    async def search_digits(
        self,
        digits: str,
        city: str | None = None,
    ) -> str:

        payload = {
            "word1": "",
            "word2": "",
            "word3": "",

            "number1": digits[0],
            "number2": digits[1],
            "number3": digits[2],
            "number4": "",

            "code": "",

            "city": city or "",
            "catid": "",
            "type": "standart",
        }

        params = {
            "number": json.dumps(
                payload,
                ensure_ascii=False,
                separators=(",", ":"),
            )
        }

        headers = {
            "User-Agent": (
                "Mozilla/5.0 "
                "(Macintosh; Intel Mac OS X 10_15_7)"
            )
        }

        async with httpx.AsyncClient(
            timeout=self.timeout,
            headers=headers,
            follow_redirects=True,
        ) as client:

            response = await client.get(
                SEARCH_URL,
                params=params,
            )

            response.raise_for_status()

            return response.text


    async def search_letters(
        self,
        letters: str,
        city: str | None = None,
    ) -> str:

        payload = {
            "word1": letters[0],
            "word2": letters[1],
            "word3": letters[2],

            "number1": "",
            "number2": "",
            "number3": "",
            "number4": "",

            "code": "",
            "city": city or "",
            "catid": "",
            "type": "standart",
        }

        params = {
            "number": json.dumps(
                payload,
                ensure_ascii=False,
                separators=(",", ":"),
            )
        }

        headers = {
            "User-Agent": (
                "Mozilla/5.0 "
                "(Macintosh; Intel Mac OS X 10_15_7)"
            )
        }

        async with httpx.AsyncClient(
            timeout=self.timeout,
            headers=headers,
            follow_redirects=True,
        ) as client:

            response = await client.get(
                SEARCH_URL,
                params=params,
            )

            response.raise_for_status()

            return response.text
        