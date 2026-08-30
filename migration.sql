-- Run this ONCE if the existing database still contains the old Telegram tables.
-- It preserves old data and moves it into the universal messages/files tables.

CREATE TABLE IF NOT EXISTS messages (
    id BIGSERIAL PRIMARY KEY,
    dataflow_dttm TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    source_type TEXT NOT NULL CHECK (source_type IN ('telegram', 'vk', 'autonomera777')),
    channel_id BIGINT NOT NULL,
    channel_username TEXT,
    message_id BIGINT NOT NULL,
    message_txt TEXT,
    UNIQUE (source_type, channel_id, message_id)
);

-- На случай, если таблица уже существовала со старым constraint
-- (только 'telegram', 'vk') — расширяем его idempotent-но.
ALTER TABLE messages DROP CONSTRAINT IF EXISTS messages_source_type_check;
ALTER TABLE messages ADD CONSTRAINT messages_source_type_check
    CHECK (source_type IN ('telegram', 'vk', 'autonomera777'));

CREATE TABLE IF NOT EXISTS files (
    id BIGSERIAL PRIMARY KEY,
    message_id BIGINT NOT NULL REFERENCES messages(id) ON DELETE CASCADE,
    file_link TEXT NOT NULL,
    file_type TEXT NOT NULL,
    file_order INTEGER NOT NULL,
    created_dttm TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

DO $$
BEGIN
    IF to_regclass('public.telegram_messages') IS NOT NULL THEN
        INSERT INTO messages (
            dataflow_dttm, source_type, channel_id, channel_username,
            message_id, message_txt
        )
        SELECT
            dataflow_dttm, 'telegram', channel_id, channel_username,
            message_id, message_txt
        FROM telegram_messages
        ON CONFLICT (source_type, channel_id, message_id) DO NOTHING;
    END IF;
END $$;

DO $$
BEGIN
    IF to_regclass('public.telegram_files') IS NOT NULL THEN
        INSERT INTO files (message_id, file_link, file_type, file_order, created_dttm)
        SELECT
            m.id, f.file_link, f.file_type, f.file_order, f.created_dttm
        FROM telegram_files f
        JOIN telegram_messages old_m ON old_m.id = f.message_id
        JOIN messages m
          ON m.source_type = 'telegram'
         AND m.channel_id = old_m.channel_id
         AND m.message_id = old_m.message_id
        WHERE NOT EXISTS (
            SELECT 1
            FROM files existing
            WHERE existing.message_id = m.id
              AND existing.file_link = f.file_link
        );
    END IF;
END $$;

CREATE INDEX IF NOT EXISTS idx_messages_source_channel
    ON messages(source_type, channel_id);
CREATE INDEX IF NOT EXISTS idx_messages_dataflow
    ON messages(dataflow_dttm);
CREATE INDEX IF NOT EXISTS idx_files_message
    ON files(message_id);
