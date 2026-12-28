BEGIN;

-- NULL keeps the previous alphabetical order until the winery edits the list.
ALTER TABLE wine_ingredients ADD COLUMN IF NOT EXISTS position INTEGER;

COMMIT;
