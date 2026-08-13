CREATE SCHEMA IF NOT EXISTS specnomer;


CREATE TABLE IF NOT EXISTS specnomer.listing (
    id BIGSERIAL PRIMARY KEY,

    external_id VARCHAR(100) NOT NULL,

    number VARCHAR(20) NOT NULL,

    region VARCHAR(255),

    seller_name VARCHAR(255),

    seller_nick VARCHAR(255),

    source VARCHAR(100) NOT NULL DEFAULT 'specnomer.org',

    source_url TEXT,

    first_seen_dttm TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    last_seen_dttm TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    CONSTRAINT uq_specnomer_listing_external_id
        UNIQUE (external_id)
);


CREATE INDEX IF NOT EXISTS idx_specnomer_listing_number
    ON specnomer.listing (number);


CREATE INDEX IF NOT EXISTS idx_specnomer_listing_last_seen
    ON specnomer.listing (last_seen_dttm);


CREATE TABLE IF NOT EXISTS specnomer.price_history (
    number VARCHAR(20) NOT NULL,

    dataflow_dttm TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    price NUMERIC(15, 2),

    region VARCHAR(255),

    external_id VARCHAR(100),

    source VARCHAR(100) NOT NULL DEFAULT 'specnomer.org',

    source_url TEXT,

    PRIMARY KEY (number, dataflow_dttm)
);


CREATE INDEX IF NOT EXISTS idx_specnomer_price_history_number
    ON specnomer.price_history (number);


CREATE INDEX IF NOT EXISTS idx_specnomer_price_history_external_id
    ON specnomer.price_history (external_id);


CREATE INDEX IF NOT EXISTS idx_specnomer_price_history_dttm
    ON specnomer.price_history (dataflow_dttm);