BEGIN;

LOCK TABLE legal_documents IN SHARE ROW EXCLUSIVE MODE;

DO $migration$
DECLARE
    cutover TIMESTAMPTZ;
    expected_hash CONSTANT TEXT := '55b28e347929a648a772ad091fe722cc92af71a84772326bb992d3f4fbffc84e'; -- pragma: allowlist secret (public HTML SHA-256)
BEGIN
    SELECT effective_at INTO cutover FROM legal_documents
     WHERE document_key = 'privacy' AND version = '2026-12-05';
    cutover := COALESCE(cutover, transaction_timestamp());

    UPDATE legal_documents
       SET retired_at = cutover
     WHERE document_key = 'privacy' AND version = '2026-10-25'
       AND content_sha256 = 'ceaa60c1cd64671486ab158f84a32a6ea2aa648d671d4a1bc6ab03947e8a2307' -- pragma: allowlist secret (public HTML SHA-256)
       AND effective_at < cutover AND (retired_at IS NULL OR retired_at = cutover);
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Versione precedente privacy assente o incompatibile';
    END IF;

    INSERT INTO legal_documents (document_key, version, title, content_sha256, effective_at)
    VALUES ('privacy', '2026-12-05', 'Informativa privacy QRFACILE', expected_hash, cutover)
    ON CONFLICT (document_key, version) DO NOTHING;

    IF NOT EXISTS (
        SELECT FROM legal_documents WHERE document_key = 'privacy' AND version = '2026-12-05'
        AND effective_at = cutover AND content_sha256 = expected_hash
        AND (retired_at IS NULL OR retired_at > cutover)
    ) OR EXISTS (
        SELECT FROM legal_documents WHERE document_key = 'privacy' AND version <> '2026-12-05'
        AND effective_at <= cutover AND (retired_at IS NULL OR retired_at > cutover)
    ) THEN
        RAISE EXCEPTION 'Catalogo privacy incompatibile con la nuova versione';
    END IF;
END;
$migration$;

COMMIT;
