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