BEGIN;
DO $$
BEGIN
 IF current_database() NOT IN ('qrfacile_staging_db','qrfacile_db') THEN
  RAISE EXCEPTION 'Unexpected module database';
 END IF;
END $$;
CREATE TABLE IF NOT EXISTS module_passes(
 id BIGSERIAL PRIMARY KEY,
 owner_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
 sku TEXT NOT NULL CHECK(sku IN ('trial','link','marketing','vcard','menu','events','quiz','warehouse','ai','business','professional')),
 source TEXT NOT NULL CHECK(source IN ('trial','simulation')),
 request_key TEXT NOT NULL,
 amount_cents INTEGER NOT NULL CHECK(amount_cents>=0),
 starts_at TIMESTAMPTZ NOT NULL,
 ends_at TIMESTAMPTZ,
 CHECK(ends_at IS NULL OR ends_at>starts_at),
 CHECK((sku='trial' AND source='trial' AND amount_cents=0) OR (sku<>'trial' AND source='simulation' AND amount_cents>0)),
 UNIQUE(owner_id, request_key)
);
CREATE UNIQUE INDEX IF NOT EXISTS module_pass_once ON module_passes(owner_id) WHERE sku='trial';
CREATE TABLE IF NOT EXISTS module_allocations(
 pass_id BIGINT NOT NULL REFERENCES module_passes(id) ON DELETE CASCADE,
 kind TEXT NOT NULL,
 resource TEXT NOT NULL,
 allocated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
 PRIMARY KEY(pass_id,kind,resource)
);
ALTER TABLE module_passes
 DROP CONSTRAINT IF EXISTS module_passes_source_check,
 DROP CONSTRAINT IF EXISTS module_passes_check1,
 ADD CONSTRAINT module_passes_source_check CHECK (
    source='trial' OR
    (current_database()='qrfacile_staging_db' AND source IN ('simulation','paypal_sandbox')) OR
    (current_database()='qrfacile_db' AND source='paypal_live')),
 ADD CONSTRAINT module_passes_check1 CHECK (
    (sku='trial' AND source='trial' AND amount_cents=0) OR
    (sku<>'trial' AND source<>'trial' AND amount_cents>0));
CREATE TABLE IF NOT EXISTS module_checkout_requests(
 owner_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
 request_key TEXT NOT NULL CHECK(request_key ~ '^[0-9a-f]{32}$'),
 PRIMARY KEY(owner_id,request_key)
);
COMMIT;
