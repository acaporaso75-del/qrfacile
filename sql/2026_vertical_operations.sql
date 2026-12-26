BEGIN;

CREATE TABLE IF NOT EXISTS warehouse_movements (
    id bigserial PRIMARY KEY,
    item_id bigint NOT NULL REFERENCES qr_items(id),
    actor_id bigint NOT NULL REFERENCES users(id),
    operation text NOT NULL CHECK (operation ~ '^[0-9a-f]{32}$'),
    delta integer NOT NULL CHECK (delta BETWEEN -9999999 AND 9999999 AND delta <> 0),
    note text NOT NULL CHECK (length(note) BETWEEN 1 AND 160),
    entered_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (item_id, operation)
);
CREATE INDEX IF NOT EXISTS warehouse_movements_history ON warehouse_movements(item_id, id DESC);

CREATE TABLE IF NOT EXISTS event_passes (
    event_id bigint NOT NULL REFERENCES qr_items(id) ON DELETE CASCADE,
    digest text NOT NULL,
    issued_at timestamptz NOT NULL DEFAULT now(),
    confirmed_at timestamptz,
    preference text,
    PRIMARY KEY (event_id, digest)
);

COMMIT;
