from datetime import date

import psycopg

from app.config import DATABASE_URL


CREATE_SEARCHES_TABLE = """
CREATE TABLE IF NOT EXISTS autonomera777_searches (
    id BIGSERIAL PRIMARY KEY,

    number VARCHAR(30) NOT NULL,

    loaded_date DATE NOT NULL
        DEFAULT CURRENT_DATE,

    loaded_dttm TIMESTAMP NOT NULL
        DEFAULT NOW(),

    UNIQUE (number, loaded_date)
);
"""


CREATE_OFFERS_TABLE = """
CREATE TABLE IF NOT EXISTS autonomera777_offers (
    id BIGSERIAL PRIMARY KEY,

    search_id BIGINT NOT NULL
        REFERENCES autonomera777_searches(id)
        ON DELETE CASCADE,

    result_number VARCHAR(30) NOT NULL,

    price NUMERIC(15, 2),

    advert_date DATE,

    seller VARCHAR(255),

    source_url TEXT,

    loaded_dttm TIMESTAMP NOT NULL
        DEFAULT NOW()
);
"""


# В отличие от autonomera777_offers (перезаписывается на каждый
# повторный /search в тот же день — кэш последнего результата, не
# история), эта таблица только дополняется: каждый вызов /browse-new,
# /search-digits, /search-letters добавляет снимок текущих
# предложений с одним общим observed_dttm на партию — для анализа
# изменения цены номера со временем.
CREATE_PRICE_HISTORY_TABLE = """
CREATE TABLE IF NOT EXISTS autonomera777_price_history (
    id BIGSERIAL PRIMARY KEY,

    number VARCHAR(30) NOT NULL,

    price NUMERIC(15, 2),

    city VARCHAR(10),

    advert_date DATE,

    seller VARCHAR(255),

    source_url TEXT,

    observed_dttm TIMESTAMP NOT NULL
        DEFAULT NOW()
);
"""

CREATE_PRICE_HISTORY_INDEXES = """
CREATE INDEX IF NOT EXISTS idx_autonomera777_price_history_number
    ON autonomera777_price_history (number);

CREATE INDEX IF NOT EXISTS idx_autonomera777_price_history_observed
    ON autonomera777_price_history (observed_dttm);
"""


# В отличие от autonomera777_price_history (строка на каждый снимок
# цены, только растёт) — одна строка на номер с последней известной
# ценой. Под get_broad_sample() (/browse-cached): чтобы не ходить на
# сайт заново за широкой выборкой по региону, читаем то, что и так
# накопили /browse-new, /search-digits, /search-letters, монитор.
CREATE_LISTING_TABLE = """
CREATE TABLE IF NOT EXISTS autonomera777_listing (
    number VARCHAR(30) PRIMARY KEY,

    price NUMERIC(15, 2),

    city VARCHAR(10),

    advert_date DATE,

    seller VARCHAR(255),

    source_url TEXT,

    first_seen_dttm TIMESTAMP NOT NULL
        DEFAULT NOW(),

    last_seen_dttm TIMESTAMP NOT NULL
        DEFAULT NOW()
);
"""

CREATE_LISTING_INDEXES = """
CREATE INDEX IF NOT EXISTS idx_autonomera777_listing_city_last_seen
    ON autonomera777_listing (city, last_seen_dttm DESC);
"""


def init_db():

    with psycopg.connect(
        DATABASE_URL
    ) as conn:

        with conn.cursor() as cur:

            cur.execute(
                CREATE_SEARCHES_TABLE
            )

            cur.execute(
                CREATE_OFFERS_TABLE
            )

            cur.execute(
                CREATE_PRICE_HISTORY_TABLE
            )

            cur.execute(
                CREATE_PRICE_HISTORY_INDEXES
            )

            cur.execute(
                CREATE_LISTING_TABLE
            )

            cur.execute(
                CREATE_LISTING_INDEXES
            )

        conn.commit()


def get_or_create_search(
    number: str,
) -> int:

    with psycopg.connect(
        DATABASE_URL
    ) as conn:

        with conn.cursor() as cur:

            cur.execute(
                """
                INSERT INTO
                    autonomera777_searches
                    (number)
                VALUES
                    (%s)
                ON CONFLICT
                    (number, loaded_date)
                DO UPDATE SET
                    loaded_dttm = NOW()
                RETURNING id;
                """,
                (number,),
            )

            search_id = cur.fetchone()[0]

        conn.commit()

    return search_id


def save_offers(
    search_id: int,
    offers: list[dict],
):

    with psycopg.connect(
        DATABASE_URL
    ) as conn:

        with conn.cursor() as cur:

            # При повторном поиске в тот же день
            # очищаем старые результаты.
            cur.execute(
                """
                DELETE FROM
                    autonomera777_offers
                WHERE
                    search_id = %s
                """,
                (search_id,),
            )

            for offer in offers:

                advert_date = None

                if offer.get("date"):

                    try:

                        day, month, year = (
                            offer["date"]
                            .split(".")
                        )

                        advert_date = date(
                            int(year),
                            int(month),
                            int(day),
                        )

                    except (
                        ValueError,
                        TypeError,
                    ):
                        advert_date = None

                cur.execute(
                    """
                    INSERT INTO
                        autonomera777_offers
                    (
                        search_id,
                        result_number,
                        price,
                        advert_date,
                        seller,
                        source_url
                    )
                    VALUES
                    (%s, %s, %s, %s, %s, %s)
                    """,
                    (
                        search_id,
                        offer["number"],
                        offer["price"],
                        advert_date,
                        offer.get("seller"),
                        offer.get("url"),
                    ),
                )

        conn.commit()


def _parse_advert_date(date_str: str | None):

    if not date_str:
        return None

    try:
        day, month, year = date_str.split(".")
        return date(int(year), int(month), int(day))
    except (ValueError, TypeError):
        return None


def save_price_history(
    offers: list[dict],
    city: str | None = None,
):
    """
    В отличие от save_offers (перезаписывает результат последнего
    поиска за день — кэш), просто ДОБАВЛЯЕТ снимок текущих
    предложений в autonomera777_price_history — используется
    /browse-new, /search-digits, /search-letters (монитор новых
    объявлений + сбор данных для similarity/обучения весов), чтобы
    не терять данные о рынке и иметь возможность анализировать
    изменение цены номера со временем.
    """

    if not offers:
        return

    with psycopg.connect(DATABASE_URL) as conn:

        with conn.cursor() as cur:

            for offer in offers:

                number = offer.get("number")

                if not number:
                    continue

                advert_date = _parse_advert_date(offer.get("date"))

                cur.execute(
                    """
                    INSERT INTO autonomera777_price_history (
                        number,
                        price,
                        city,
                        advert_date,
                        seller,
                        source_url
                    )
                    VALUES (%s, %s, %s, %s, %s, %s)
                    """,
                    (
                        number,
                        offer.get("price"),
                        city,
                        advert_date,
                        offer.get("seller"),
                        offer.get("url"),
                    ),
                )

                cur.execute(
                    """
                    INSERT INTO autonomera777_listing (
                        number,
                        price,
                        city,
                        advert_date,
                        seller,
                        source_url,
                        first_seen_dttm,
                        last_seen_dttm
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, NOW(), NOW())
                    ON CONFLICT (number)
                    DO UPDATE SET
                        price = EXCLUDED.price,
                        city = EXCLUDED.city,
                        advert_date = EXCLUDED.advert_date,
                        seller = EXCLUDED.seller,
                        source_url = EXCLUDED.source_url,
                        last_seen_dttm = NOW()
                    """,
                    (
                        number,
                        offer.get("price"),
                        city,
                        advert_date,
                        offer.get("seller"),
                        offer.get("url"),
                    ),
                )

        conn.commit()


def get_broad_sample(limit: int = 240) -> list[dict]:
    """
    Широкая выборка Москва/область из autonomera777_listing (одна
    строка на номер, не на снимок цены) — без похода на сайт,
    используется вместо постраничного /browse-new (см.
    app/similarity/client.py). Города "78"/"51" — см.
    app/pricing/region_groups.py::CITY_MAPPING (Москва/область).
    """

    query = """
        SELECT number, price, city, source_url
        FROM autonomera777_listing
        WHERE city IN ('78', '51')
          AND price IS NOT NULL
        ORDER BY last_seen_dttm DESC
        LIMIT %s
    """

    with psycopg.connect(DATABASE_URL) as conn:

        with conn.cursor() as cur:

            cur.execute(query, (limit,))

            rows = cur.fetchall()

    return [
        {
            "number": row[0],
            "price": row[1],
            "city": row[2],
            "url": row[3],
        }
        for row in rows
    ]