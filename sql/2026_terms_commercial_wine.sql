BEGIN;

LOCK TABLE legal_documents IN SHARE ROW EXCLUSIVE MODE;

DO $migration$
DECLARE
    cutover CONSTANT TIMESTAMPTZ := TIMESTAMPTZ '2026-12-09 00:00:00+01';
    expected_hash CONSTANT TEXT := '40f5ebde7c695d1b14c564a50d39511e0aa1fbdcc4d724bdfbcde5933b37047b'; -- pragma: allowlist secret (public HTML SHA-256)
BEGIN
    UPDATE legal_documents
       SET retired_at = cutover
     WHERE document_key = 'terms' AND version = '2026-11-30'
       AND content_sha256 = '5756fcde125da95b1fffaf33e779c0cea48ff8c3f8cf8e0a561be2dfc3301fcf' -- pragma: allowlist secret (public HTML SHA-256)
       AND effective_at < cutover AND (retired_at IS NULL OR retired_at = cutover);
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Versione precedente dei Termini assente o incompatibile';
    END IF;

    INSERT INTO legal_documents (document_key, version, title, content_sha256, effective_at)
    VALUES ('terms', '2026-12-09', 'Termini di servizio QRFACILE', expected_hash, cutover)
    ON CONFLICT (document_key, version) DO NOTHING;

    IF NOT EXISTS (
        SELECT FROM legal_documents WHERE document_key = 'terms' AND version = '2026-12-09'
        AND effective_at = cutover AND content_sha256 = expected_hash
        AND (retired_at IS NULL OR retired_at > cutover)
    ) OR EXISTS (
        SELECT FROM legal_documents WHERE document_key = 'terms' AND version <> '2026-12-09'
        AND effective_at <= cutover AND (retired_at IS NULL OR retired_at > cutover)
    ) THEN
        RAISE EXCEPTION 'Catalogo dei Termini incompatibile con la nuova versione';
    END IF;
END;
$migration$;

COMMIT;
