BEGIN;
CREATE TABLE IF NOT EXISTS shield_events (
 id uuid PRIMARY KEY, ts timestamptz NOT NULL DEFAULT now(), tenant bigint NOT NULL,
 qr bigint, file_id uuid, kind text NOT NULL, severity text NOT NULL CHECK(severity IN ('P1','P2','P3','P4')),
 reason text NOT NULL, action text NOT NULL, actor bigint, closed_by bigint, closed_at timestamptz,
 dedup text UNIQUE NOT NULL, repeats integer NOT NULL DEFAULT 1
);
CREATE INDEX IF NOT EXISTS shield_events_time ON shield_events(tenant,ts DESC);
CREATE INDEX IF NOT EXISTS shield_events_open ON shield_events(ts DESC) WHERE closed_at IS NULL;
CREATE TABLE IF NOT EXISTS shield_outbox (
 event_id uuid PRIMARY KEY REFERENCES shield_events(id), attempts int NOT NULL DEFAULT 0,
 due timestamptz DEFAULT now(), sent timestamptz, dead boolean NOT NULL DEFAULT false
);
CREATE INDEX IF NOT EXISTS shield_due ON shield_outbox(due) WHERE sent IS NULL AND NOT dead;
CREATE TABLE IF NOT EXISTS shield_scans (
 id uuid PRIMARY KEY, tenant bigint NOT NULL, ts timestamptz DEFAULT now(), digest text NOT NULL,
 state text NOT NULL CHECK(state IN ('PENDING','SCANNING','CLEAN','REJECTED','QUARANTINED','ERROR','REVIEW_REQUIRED')),
 duration_ms int, purpose text NOT NULL, ext text NOT NULL
);
CREATE INDEX IF NOT EXISTS shield_scans_time ON shield_scans(tenant,ts DESC);
CREATE TABLE IF NOT EXISTS shield_checks (
 id bigserial PRIMARY KEY, tenant bigint NOT NULL, qr bigint, digest text NOT NULL,
 ts timestamptz DEFAULT now(), state text NOT NULL, reason text NOT NULL, actor bigint, operation text NOT NULL
);
CREATE INDEX IF NOT EXISTS shield_checks_time ON shield_checks(tenant,ts DESC);
CREATE INDEX IF NOT EXISTS shield_checks_qr ON shield_checks(tenant,qr,ts DESC);
CREATE TABLE IF NOT EXISTS shield_versions (
 id bigserial PRIMARY KEY, tenant bigint NOT NULL, qr bigint NOT NULL, actor bigint NOT NULL,
 ts timestamptz DEFAULT now(), target text NOT NULL, digest text NOT NULL,
 reason text NOT NULL, kind text NOT NULL, valid_until timestamptz NOT NULL
);
ALTER TABLE shield_versions ADD COLUMN IF NOT EXISTS host_digest text;
CREATE INDEX IF NOT EXISTS shield_versions_qr ON shield_versions(tenant,qr,id DESC);
CREATE INDEX IF NOT EXISTS shield_versions_latest ON shield_versions(qr,id DESC);
CREATE TABLE IF NOT EXISTS shield_rules (
 tenant bigint NOT NULL, digest text NOT NULL, decision text NOT NULL CHECK(decision IN ('BLOCKED','VERIFIED')),
 expires timestamptz NOT NULL, actor bigint NOT NULL, PRIMARY KEY(tenant,digest,decision)
);
CREATE TABLE IF NOT EXISTS shield_rate (
 actor bigint NOT NULL, org bigint NOT NULL, ts timestamptz DEFAULT now(), operation text NOT NULL
);
CREATE INDEX IF NOT EXISTS shield_rate_actor ON shield_rate(actor,ts);
CREATE INDEX IF NOT EXISTS shield_rate_org ON shield_rate(org,ts);
CREATE TABLE IF NOT EXISTS shield_health (
 component text PRIMARY KEY, state text NOT NULL, detail text NOT NULL, ts timestamptz DEFAULT now()
);
CREATE TABLE IF NOT EXISTS shield_wine_labels (
 id bigserial PRIMARY KEY, tenant bigint NOT NULL, qr bigint NOT NULL, actor bigint NOT NULL,
 ts timestamptz NOT NULL DEFAULT now(), data jsonb NOT NULL, signature text NOT NULL
);
CREATE INDEX IF NOT EXISTS shield_wine_latest ON shield_wine_labels(tenant,qr,id DESC);
COMMIT;
