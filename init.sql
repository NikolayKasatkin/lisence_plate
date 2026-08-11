CREATE TABLE IF NOT EXISTS messages (
    id BIGSERIAL PRIMARY KEY,
    dataflow_dttm TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    source_type TEXT NOT NULL CHECK (source_type IN ('telegram', 'vk')),
    channel_id BIGINT NOT NULL,
    channel_username TEXT,
    message_id BIGINT NOT NULL,
    message_txt TEXT,
    UNIQUE (source_type, channel_id, message_id)
);

CREATE TABLE IF NOT EXISTS files (
    id BIGSERIAL PRIMARY KEY,
    message_id BIGINT NOT NULL REFERENCES messages(id) ON DELETE CASCADE,
    file_link TEXT NOT NULL,
    file_type TEXT NOT NULL,
    file_order INTEGER NOT NULL,
    created_dttm TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_messages_source_channel
    ON messages(source_type, channel_id);
CREATE INDEX IF NOT EXISTS idx_messages_dataflow
    ON messages(dataflow_dttm);
CREATE INDEX IF NOT EXISTS idx_files_message
    ON files(message_id);
