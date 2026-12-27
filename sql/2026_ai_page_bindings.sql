BEGIN;
DO $$
BEGIN
 IF current_database() NOT IN ('qrfacile_staging_db','qrfacile_db') THEN
  RAISE EXCEPTION 'Unknown database';
 END IF;
END $$;
CREATE TABLE IF NOT EXISTS ai_studio_assets(
 owner_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
 digest TEXT NOT NULL, webp TEXT NOT NULL, PRIMARY KEY(owner_id,digest)
);
CREATE TABLE IF NOT EXISTS ai_studio_designs(
 id BIGSERIAL PRIMARY KEY,
 owner_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
 module TEXT NOT NULL CHECK(module IN ('wine','link','vcard','marketing','events','menu','warehouse','quiz')),
 created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
 model TEXT NOT NULL, prompt JSONB NOT NULL, proposals JSONB NOT NULL,
 action TEXT NOT NULL CHECK(action IN ('generate','approve_preview','restore','cancel')),
 selected SMALLINT CHECK(selected BETWEEN 0 AND 2),
 reviewer_id BIGINT REFERENCES users(id) ON DELETE CASCADE,
 source_id BIGINT,
 CHECK ((action='approve_preview')=(selected IS NOT NULL)),
 CHECK (reviewer_id IS NULL OR reviewer_id=owner_id)
);
CREATE INDEX IF NOT EXISTS ai_studio_history ON ai_studio_designs(owner_id,module,id DESC);
CREATE TABLE IF NOT EXISTS ai_page_bindings(
 module TEXT NOT NULL,
 slug TEXT NOT NULL,
 owner_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
 design_id BIGINT NOT NULL REFERENCES ai_studio_designs(id) ON DELETE CASCADE,
 PRIMARY KEY(module,slug)
);
COMMIT;
