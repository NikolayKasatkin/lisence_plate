from datetime import datetime, timezone

import psycopg

from app.config import DATABASE_URL
from app.specnomer.client import SpecnomerListing


class SpecnomerRepository:

    def __init__(self, database_url: str = DATABASE_URL):
        self.database_url = database_url

    def mark_new(
        self,
        items: list[dict],
    ) -> list[dict]:
        """
        Вставляет объявления в specnomer.listing, если их там
        ещё нет, и возвращает только те, что оказались новыми
        (уже существующие по external_id — молча пропускаются).

        Используется мониторингом новых объявлений
        (app/specnomer_monitor.py) для дедупликации.
        """

        if not items:
            return []

        new_items = []

        with psycopg.connect(self.database_url) as conn:

            with conn.cursor() as cur:

                for item in items:

                    external_id = item.get("external_id")

                    if not external_id:
                        continue

                    cur.execute(
                        """
                        INSERT INTO specnomer.listing (
                            external_id,
                            number,
                            region,
                            seller_name,
                            seller_nick,
                            source,
                            source_url
                        )
                        VALUES (%s, %s, %s, %s, %s, %s, %s)
                        ON CONFLICT (external_id)
                        DO NOTHING
                        RETURNING external_id
                        """,
                        (
                            external_id,
                            item.get("number"),
                            item.get("region"),
                            item.get("seller_name"),
                            item.get("seller_nick"),
                            item.get("source", "specnomer.org"),
                            item.get("source_url"),
                        ),
                    )

                    if cur.fetchone():
                        new_items.append(item)

            conn.commit()

        return new_items

    def save_results(
        self,
        items: list[SpecnomerListing],
    ) -> None:

        if not items:
            return

        # Один timestamp на весь запуск.
        # Благодаря этому PK (number, dataflow_dttm)
        # будет уникальным внутри одного запуска.
        dataflow_dttm = datetime.now(timezone.utc)

        with psycopg.connect(self.database_url) as conn:

            with conn.cursor() as cur:

                for item in items:

                    if not item.external_id:
                        continue

                    # 1. Сохраняем объявление (+ текущую цену — нужна
                    # для get_broad_sample(), без похода в price_history)
                    cur.execute(
                        """
                        INSERT INTO specnomer.listing (
                            external_id,
                            number,
                            region,
                            seller_name,
                            seller_nick,
                            source,
                            source_url,
                            price,
                            first_seen_dttm,
                            last_seen_dttm
                        )
                        VALUES (
                            %s, %s, %s, %s, %s,
                            %s, %s, %s, %s, %s
                        )
                        ON CONFLICT (external_id)
                        DO UPDATE SET
                            number = EXCLUDED.number,
                            region = EXCLUDED.region,
                            seller_name = EXCLUDED.seller_name,
                            seller_nick = EXCLUDED.seller_nick,
                            source = EXCLUDED.source,
                            source_url = EXCLUDED.source_url,
                            price = EXCLUDED.price,
                            last_seen_dttm = EXCLUDED.last_seen_dttm
                        """,
                        (
                            item.external_id,
                            item.number,
                            item.region,
                            item.seller_name,
                            item.seller_nick,
                            item.source,
                            item.source_url,
                            item.price,
                            dataflow_dttm,
                            dataflow_dttm,
                        ),
                    )

                    # 2. Сохраняем историю цены
                    if item.number:

                        cur.execute(
                            """
                            INSERT INTO specnomer.price_history (
                                number,
                                dataflow_dttm,
                                price,
                                region,
                                external_id,
                                source,
                                source_url
                            )
                            VALUES (
                                %s, %s, %s, %s,
                                %s, %s, %s
                            )
                            ON CONFLICT (
                                number,
                                dataflow_dttm
                            )
                            DO NOTHING
                            """,
                            (
                                item.number,
                                dataflow_dttm,
                                item.price,
                                item.region,
                                item.external_id,
                                item.source,
                                item.source_url,
                            ),
                        )

            conn.commit()

    def get_broad_sample(self, limit: int = 240) -> list[dict]:
        """
        Широкая выборка Москва/область из specnomer.listing (одна
        строка на объявление, не на снимок цены — на порядок меньше
        price_history и не растёт с каждым запросом) — последняя
        известная цена, самые недавно замеченные первыми. Не ходит
        на сайт вообще: используется вместо повторного постраничного
        /browse-new (см. app/similarity/client.py) — ту же by-region
        выборку и так постоянно пополняет монитор (раз в 30 минут) и
        любой другой трафик через specnomer.

        DISTINCT ON (number) — таблица уникальна по external_id, не
        по номеру: если объявление перевыставили (новый external_id
        на тот же номер), в ней окажется несколько строк на один
        номер с разной ценой. Берём самую свежую.
        """

        query = """
            SELECT number, price, region, external_id, source, source_url
            FROM (
                SELECT DISTINCT ON (number)
                    number, price, region, external_id, source, source_url,
                    last_seen_dttm
                FROM specnomer.listing
                WHERE region IN ('Москва', 'Московская область')
                  AND price IS NOT NULL
                ORDER BY number, last_seen_dttm DESC
            ) latest
            ORDER BY last_seen_dttm DESC
            LIMIT %s
        """

        with psycopg.connect(self.database_url) as conn:

            with conn.cursor() as cur:

                cur.execute(query, (limit,))

                rows = cur.fetchall()

        return [
            {
                "number": row[0],
                "price": row[1],
                "region": row[2],
                "external_id": row[3],
                "source": row[4],
                "source_url": row[5],
            }
            for row in rows
        ]