BEGIN;
ALTER TABLE business_cards ADD COLUMN IF NOT EXISTS editor_user_id bigint REFERENCES users(id) ON DELETE SET NULL;
CREATE INDEX IF NOT EXISTS business_cards_editor_idx ON business_cards(editor_user_id) WHERE editor_user_id IS NOT NULL;
COMMIT;
