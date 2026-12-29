BEGIN;

-- Toglie il legame fra commissioni e richieste. Importi e stati non cambiano.
-- La versione precedente dell'app funziona anche con la colonna presente: per tornare indietro basta
-- l'app, e questo file serve solo se si vuole togliere anche la colonna.
-- Si ferma se uno studio ha piu' richieste aperte: senza la colonna non si saprebbe piu' quali
-- commissioni contiene ciascuna. Si puo' rieseguire.
SET LOCAL lock_timeout = '10s';

LOCK TABLE payout_requests, commission_ledger IN SHARE ROW EXCLUSIVE MODE;

DO $$
BEGIN
    IF EXISTS (
        SELECT 1 FROM payout_requests
         WHERE lower(status) = 'requested'
         GROUP BY studio_user_id
        HAVING count(*) > 1
    ) THEN
        RAISE EXCEPTION 'Uno studio ha piu'' richieste aperte: chiuderle prima di togliere il legame';
    END IF;
END $$;

DROP INDEX IF EXISTS idx_commission_ledger_payout_request;
ALTER TABLE commission_ledger DROP COLUMN IF EXISTS payout_request_id;

COMMIT;
