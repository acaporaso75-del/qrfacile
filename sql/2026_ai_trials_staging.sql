BEGIN;
DO $$
BEGIN
 IF current_database() <> 'qrfacile_staging_db' THEN
  RAISE EXCEPTION 'Staging only';
 END IF;
END $$;
CREATE TABLE IF NOT EXISTS ai_studio_trials(
 owner_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
 module TEXT NOT NULL,
 project BIGINT NOT NULL,
 slug TEXT UNIQUE NOT NULL,
 design_id BIGINT NOT NULL REFERENCES ai_studio_designs(id) ON DELETE CASCADE,
 active BOOLEAN NOT NULL DEFAULT TRUE,
 PRIMARY KEY(owner_id,module,project)
);
COMMIT;
