import httpx

from app.config import SPECNOMER_API_URL


class SpecnomerAPIClient:

    def __init__(
        self,
        base_url: str = SPECNOMER_API_URL,
        timeout: float = 30.0,
    ):
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

    async def search(
        self,
        number: str,
    ) -> dict:

        url = f"{self.base_url}/search"

        async with httpx.AsyncClient(
            timeout=self.timeout
        ) as client:

            response = await client.post(
                url,
                json={
                    "number": number,
                },
            )

            response.raise_for_status()

            return response.json()