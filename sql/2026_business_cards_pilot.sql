BEGIN;
CREATE TABLE IF NOT EXISTS business_cards (
    slug text PRIMARY KEY CHECK (slug ~ '^[0-9a-f]{24}$'),
    owner_user_id bigint NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    draft jsonb NOT NULL,
    published jsonb,
    revision bigint NOT NULL DEFAULT 1,
    updated_at timestamptz NOT NULL DEFAULT now(),
    published_at timestamptz
);
ALTER TABLE business_cards ADD COLUMN IF NOT EXISTS suspended_at timestamptz;
CREATE INDEX IF NOT EXISTS business_cards_owner_idx ON business_cards(owner_user_id);
COMMIT;
