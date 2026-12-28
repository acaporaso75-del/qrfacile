# PostgreSQL e migrazione

Applicare sql/2026_shield_v1.sql con psql -v ON_ERROR_STOP=1 solo dopo aver verificato ambiente e backup. SQL additivo in transazione, tabelle e indici con IF NOT EXISTS. Provato due volte nello stesso schema sintetico. Nessuna migrazione aziendale. Sono necessarie le tabelle applicative users, qr_items con colonne dei moduli verticali e le autorizzazioni per il ruolo di servizio.

* shield_events unisce audit e incidenti. shield_outbox riferisce la chiave UUID. Chiusura e attore sono registrati sul record. Registro non immutabile.
* shield_scans conserva UUID, account, hash, stato, durata, categoria ed estensione. Il file privato usa account/UUID. I file sospesi non vengono pubblicati né cancellati dal timer.
* shield_checks conserva hash, ragione, evento applicativo e operatore. shield_versions conserva la destinazione necessaria al ripristino e la validità locale. Per query o frammenti resta solo l’impronta, il ripristino automatico è escluso. La destinazione è un dato riservato nel DB, non esportato. Limitare accessi e backup, evitare URL con segreti e definire cifratura e retention dello storico prima del go-live.
* shield_rules registra approvazioni e blocchi. Zero indica una regola globale. shield_rate coordina le quote fra worker, shield_health conserva lo stato operativo.
* Isolamento applicativo per proprietario e QR nel controllo e ripristino. Le azioni admin sono globali. Non è implementata RLS. L'organizzazione non è sempre presente nei moduli preesistenti. Obbligatorio riesame delle deleghe.

Il worker elimina i bucket di frequenza dopo un giorno e le scansioni concluse CLEAN/REJECTED e verifiche positive dopo SHIELD_RETENTION_DAYS, inizialmente 30. Incidenti, outbox, storico, regole e file trattenuti necessitano politica separata. Il rollback non elimina tabelle o record. Per schema e backup seguire 12.

La migrazione v1 aggiornata aggiunge shield_wine_labels. Il codice inserisce una riga per approvazione con attore, tenant, QR, data, due pagine e HMAC-SHA256. L'indice serve le due versioni più recenti. Proteggere lo storico e la sequenza, riservare al ruolo applicativo SELECT e INSERT più USAGE per la sequenza. Non applicare la scadenza degli eventi alle etichette attive. La verifica rileva variazioni dei dati firmati, senza garantire disponibilità dopo cancellazione o protezione dal ripristino di un intero database passato. Prevedere backup e controllo delle versioni separati.
