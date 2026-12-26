BEGIN;

CREATE TABLE IF NOT EXISTS marketing_campaigns (
    slug text PRIMARY KEY CHECK (slug ~ '^[0-9a-f]{24}$'),
    owner_id bigint NOT NULL REFERENCES users(id),
    draft jsonb NOT NULL,
    published jsonb,
    paused boolean NOT NULL DEFAULT false,
    revision integer NOT NULL DEFAULT 1,
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS marketing_campaign_owner_idx
    ON marketing_campaigns (owner_id, updated_at DESC);

CREATE TABLE IF NOT EXISTS marketing_days (
    campaign text NOT NULL REFERENCES marketing_campaigns(slug) ON DELETE CASCADE,
    day date NOT NULL,
    openings bigint NOT NULL DEFAULT 0,
    PRIMARY KEY (campaign, day)
);

COMMIT;
