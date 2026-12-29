BEGIN;

-- Lega ogni commissione alla richiesta di pagamento che la contiene.
-- Si puo' rieseguire: va rieseguita subito dopo aver acceso la nuova versione dell'app, per collegare
-- anche le richieste nate fra la prima esecuzione e il rilascio.
-- Non cambia importi ne' stati. Se una tabella manca si ferma senza lasciare modifiche.
SET LOCAL lock_timeout = '10s';

LOCK TABLE payout_requests, commission_ledger IN SHARE ROW EXCLUSIVE MODE;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_attribute
         WHERE attrelid = 'commission_ledger'::regclass AND attname = 'payout_request_id' AND NOT attisdropped
    ) THEN
        ALTER TABLE commission_ledger ADD COLUMN payout_request_id BIGINT REFERENCES payout_requests(id);
    END IF;
END $$;

CREATE INDEX IF NOT EXISTS idx_commission_ledger_payout_request
    ON commission_ledger (payout_request_id);

-- Una commissione non pagata non resta legata a una richiesta gia' chiusa.
UPDATE commission_ledger c
   SET payout_request_id = NULL
  FROM payout_requests p
 WHERE p.id = c.payout_request_id
   AND c.status <> 'paid'
   AND lower(p.status) <> 'requested';

-- Si collega solo quando non ci sono dubbi: lo studio ha una sola richiesta aperta senza commissioni
-- collegate, e le sue commissioni richieste e non collegate danno esattamente quell'importo.
WITH da_collegare AS (
    SELECT min(p.id) AS id, p.studio_user_id, round(min(p.amount_eur)::numeric, 2) AS importo
      FROM payout_requests p
     WHERE lower(p.status) = 'requested'
       AND NOT EXISTS (SELECT 1 FROM commission_ledger c WHERE c.payout_request_id = p.id)
     GROUP BY p.studio_user_id
    HAVING count(*) = 1
), libere AS (
    SELECT studio_user_id, round(sum(amount_eur)::numeric, 2) AS importo
      FROM commission_ledger
     WHERE status = 'requested' AND payout_request_id IS NULL
     GROUP BY studio_user_id
)
UPDATE commission_ledger c
   SET payout_request_id = r.id
  FROM da_collegare r
  JOIN libere l ON l.studio_user_id = r.studio_user_id AND l.importo = r.importo
 WHERE c.studio_user_id = r.studio_user_id
   AND c.status = 'requested'
   AND c.payout_request_id IS NULL;

-- Le richieste aperte che restano da controllare a mano: finche' non tornano, l'app non le chiude.
DO $$
DECLARE
    da_controllare TEXT;
BEGIN
    SELECT string_agg(p.id::text, ', ' ORDER BY p.id) INTO da_controllare
      FROM payout_requests p
     WHERE lower(p.status) = 'requested'
       AND round(p.amount_eur::numeric, 2) IS DISTINCT FROM (
           SELECT round(sum(c.amount_eur)::numeric, 2) FROM commission_ledger c
            WHERE c.payout_request_id = p.id AND c.status = 'requested');
    IF da_controllare IS NOT NULL THEN
        RAISE WARNING 'Richieste di pagamento da collegare a mano: %', da_controllare;
    END IF;
END $$;

COMMIT;
