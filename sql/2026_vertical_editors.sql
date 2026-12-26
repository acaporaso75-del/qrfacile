BEGIN;

-- Older installations constrain qr_type to the original three families.
-- Expand that exact constraint only. Refuse an unreviewed local definition.
DO $guard$
DECLARE
    original text;
BEGIN
    SELECT pg_get_constraintdef(oid) INTO original FROM pg_constraint
    WHERE conrelid='public.qr_items'::regclass AND conname='qr_items_qr_type_check';
    IF original = $old$CHECK ((qr_type = ANY (ARRAY['cantina'::text, 'modulare'::text, 'external'::text])))$old$ THEN
        ALTER TABLE public.qr_items DROP CONSTRAINT qr_items_qr_type_check;
        ALTER TABLE public.qr_items ADD CONSTRAINT qr_items_qr_type_check
            CHECK (qr_type IN ('cantina', 'modulare', 'external') OR
                (qr_type IN ('menu', 'quiz', 'events', 'warehouse') AND module IS NOT NULL AND module = qr_type));
    ELSIF original IS NOT NULL AND NOT (
        original LIKE '%''menu''::text%' AND original LIKE '%''events''::text%' AND
        original LIKE '%''quiz''::text%' AND original LIKE '%''warehouse''::text%' AND
        original LIKE '%module = qr_type%') THEN
        RAISE EXCEPTION 'Unexpected qr_items_qr_type_check, review before upgrading';
    END IF;
END $guard$;

INSERT INTO module_switches (key, enabled) VALUES
    ('menu', false), ('quiz', false), ('events', false), ('warehouse', false)
ON CONFLICT (key) DO NOTHING;

COMMIT;
