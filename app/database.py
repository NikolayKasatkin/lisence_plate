import psycopg
from pathlib import Path

from app.config import DATABASE_URL


def ensure_schema():
    # Idempotent migration: safe on both a new and an existing PostgreSQL volume.
    sql = Path("/app/migration.sql").read_text(encoding="utf-8")
    with psycopg.connect(DATABASE_URL) as conn:
        with conn.cursor() as cur:
            cur.execute(sql)
        conn.commit()


def save_message(source_type, channel_id, channel_username, message_id, message_txt):
    query = """
        INSERT INTO messages (
            source_type,
            channel_id,
            channel_username,
            message_id,
            message_txt
        )
        VALUES (%s, %s, %s, %s, %s)
        ON CONFLICT (source_type, channel_id, message_id)
        DO NOTHING
        RETURNING id;
    """
    with psycopg.connect(DATABASE_URL) as conn:
        with conn.cursor() as cur:
            cur.execute(
                query,
                (source_type, channel_id, channel_username, message_id, message_txt),
            )
            row = cur.fetchone()
        conn.commit()
    return row[0] if row else None


def save_file(parent_message_id, file_link, file_type, file_order):
    query = """
        INSERT INTO files (
            message_id,
            file_link,
            file_type,
            file_order
        )
        VALUES (%s, %s, %s, %s);
    """
    with psycopg.connect(DATABASE_URL) as conn:
        with conn.cursor() as cur:
            cur.execute(query, (parent_message_id, file_link, file_type, file_order))
        conn.commit()
