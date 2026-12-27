BEGIN;
CREATE TABLE IF NOT EXISTS smartcard_sales (
    order_id BIGINT PRIMARY KEY REFERENCES orders(id),
    owner_id BIGINT NOT NULL REFERENCES users(id),
    environment TEXT NOT NULL CHECK(environment IN ('sandbox','live')),
    seats INTEGER NOT NULL CHECK(seats IN (1,5,10)),
    starts_at TIMESTAMPTZ NOT NULL,
    ends_at TIMESTAMPTZ NOT NULL CHECK(ends_at > starts_at),
    CHECK ((environment='live' AND current_database()='qrfacile_db')
        OR (environment='sandbox' AND current_database()='qrfacile_staging_db'))
);
CREATE INDEX IF NOT EXISTS smartcard_sales_owner ON smartcard_sales(owner_id,environment,ends_at);
COMMIT;
