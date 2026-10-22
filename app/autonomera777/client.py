import asyncio
import json
import logging
import os
import random
import re

import httpx


logger = logging.getLogger(__name__)


# autonomera777.ru блокирует датацентр-диапазоны (было заблокировано
# сначала с hip, потом и с selectel, куда сервис переносили именно
# из-за этого) — ходим через residential-прокси. Пусто/не задано ->
# запросы идут напрямую (как раньше).
#
# Пул прокси даёт отдельный IP на каждый порт в диапазоне (у
# proxy.market — 10000-10999): если URL содержит "{port}", на каждое
# подключение подставляем случайный порт из диапазона — иначе весь
# трафик (сотни запросов/час) идёт с одного-единственного IP, который
# сайт может зафлагать так же, как раньше банил целый датацентр.
PROXY_URL_TEMPLATE = os.getenv("AUTONOMERA777_PROXY_URL") or None
PROXY_PORT_MIN = int(os.getenv("AUTONOMERA777_PROXY_PORT_MIN", "10000"))
PROXY_PORT_MAX = int(os.getenv("AUTONOMERA777_PROXY_PORT_MAX", "10999"))


def get_proxy_url() -> str | None:

    if not PROXY_URL_TEMPLATE:
        return None

    if "{port}" not in PROXY_URL_TEMPLATE:
        return PROXY_URL_TEMPLATE

    port = random.randint(PROXY_PORT_MIN, PROXY_PORT_MAX)

    return PROXY_URL_TEMPLATE.format(port=port)


BASE_URL = "https://autonomera777.ru"
SEARCH_URL = (
    f"{BASE_URL}/ajax/get_numbers.php"
)

PAGE_SIZE = 20

ADVERT_ID_RE = re.compile(r"advert-id-\d+")

DEFAULT_HEADERS = {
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

    async def _fetch_page(
        self,
        payload: dict,
        page: int,
        attempts: int = 6,
    ) -> str | None:
        """
        Один запрос страницы, с ретраем на СВЕЖЕЙ ноде прокси.

        Пул residential-прокси (pool.proxy.market) отдаёт заметную
        долю дохлых нод ("503 No exit node" и т.п., ~35% на ноду) —
        каждая попытка поднимает НОВЫЙ AsyncClient с новым
        get_proxy_url() (новый порт = новый IP), а не переиспользует
        клиент с уже мёртвой нодой. При 35%-й вероятности отказа
        одной ноды 6 попыток подряд проваливаются с шансом ~0.18%
        (0.35^6) — не "никогда", но практически никогда, при этом
        и не бесконечно долго при полностью упавшем пуле.

        Таймаут на ПОПЫТКУ — короче self.timeout специально: дохлая
        нода обычно отваливается за доли секунды (503/504 от самого
        прокси), а self.timeout=30 на каждую из 6 попыток давал бы
        до 180с на одну страницу — вызывающий код (aggregator.py и
        др.) ждёт нас максимум ~70с, и раньше за этот бюджет не
        успевали даже 2-3 медленные попытки подряд, роняя запрос
        ошибкой ещё ДО того, как ретраи сами нашли бы живую ноду.
        """

        attempt_timeout = min(self.timeout, 10)

        params = {
            "number": json.dumps(
                payload,
                ensure_ascii=False,
                separators=(",", ":"),
            ),
            "start": str(page * PAGE_SIZE),
        }

        for attempt in range(attempts):

            try:

                async with httpx.AsyncClient(
                    timeout=attempt_timeout,
                    headers=DEFAULT_HEADERS,
                    follow_redirects=True,
                    proxy=get_proxy_url(),
                ) as client:

                    response = await client.get(
                        SEARCH_URL,
                        params=params,
                    )

                    response.raise_for_status()

                    return response.text

            except Exception:

                logger.warning(
                    "Autonomera777 page failed: page=%s attempt=%s/%s",
                    page,
                    attempt + 1,
                    attempts,
                    exc_info=True,
                )

        return None

    async def _fetch_pages(
        self,
        payload: dict,
        max_pages: int = 5,
        request_delay: float = 0.3,
    ) -> str:
        """
        Постранично собирает HTML со всех страниц результата.

        autonomera777.ru отдаёт максимум PAGE_SIZE (20)
        объявлений за один запрос — следующая страница
        запрашивается через параметр `start` (offset).
        """

        html_parts = []

        for page in range(max_pages):

            page_html = await self._fetch_page(payload, page)

            if page_html is None:

                # В отличие от прежнего поведения — НЕ отдаём молча
                # то, что успели собрать: неполная выдача (например,
                # без второй страницы) незаметно занижает
                # медиану/количество похожих номеров, выглядя как
                # обычный успешный результат. Кидаем исключение —
                # вызывающий код (aggregator.py) уже трактует сбой
                # запроса как "не знаем", а не как "ноль объявлений",
                # и почти всегда переживает единичный сбой без потерь:
                # в 30-минутном мониторе следующий цикл повторит
                # запрос заново, а в ансамбле есть fallback только на
                # specnomer.
                raise RuntimeError(
                    f"Autonomera777 page fetch exhausted retries: "
                    f"page={page}"
                )

            html_parts.append(page_html)

            count = len(
                ADVERT_ID_RE.findall(page_html)
            )

            if count < PAGE_SIZE:
                break

            if (
                request_delay > 0
                and page < max_pages - 1
            ):
                await asyncio.sleep(request_delay)

        return "".join(html_parts)

    async def search(
        self,
        number: str,
        max_pages: int = 5,
    ) -> str:

        payload = self.build_payload(
            number
        )

        logger.info(
            "Autonomera777 search: %s",
            number,
        )

        return await self._fetch_pages(
            payload,
            max_pages=max_pages,
        )

    async def search_digits(
        self,
        digits: str,
        city: str | None = None,
        max_pages: int = 5,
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

        logger.info(
            "Autonomera777 search-digits: %s city=%s",
            digits,
            city,
        )

        return await self._fetch_pages(
            payload,
            max_pages=max_pages,
        )

    async def search_letters(
        self,
        letters: str,
        city: str | None = None,
        max_pages: int = 5,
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

        logger.info(
            "Autonomera777 search-letters: %s city=%s",
            letters,
            city,
        )

        return await self._fetch_pages(
            payload,
            max_pages=max_pages,
        )

    async def browse_new(
        self,
        city: str,
    ) -> str:
        """
        Возвращает ленту последних объявлений по городу
        без фильтра по конкретному номеру/буквам.

        Специально БЕЗ пагинации: мониторингу новых
        объявлений нужна только самая свежая страница.
        """

        payload = {
            "word1": "",
            "word2": "",
            "word3": "",

            "number1": "",
            "number2": "",
            "number3": "",
            "number4": "",

            "code": "",

            "city": city,
            "catid": "",
            "type": "standart",
        }

        logger.info(
            "Autonomera777 browse: city=%s",
            city,
        )

        html = await self._fetch_page(payload, page=0)

        if html is None:
            raise RuntimeError(
                f"Autonomera777 browse failed after retries: city={city}"
            )

        return html
