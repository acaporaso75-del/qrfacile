# Connettore Marta

Esaminati marta_control_room.py, registrazione eventi, funzioni list_daily_worklist, update_daily_worklist_task, build_approval_center e servizi operativi. I nomi delle funzioni non costituiscono un contratto di ingestione. Non sono stati verificati un endpoint Shield di test, l'instradamento Decision Core, il bus di eventi, la delega di approvazione o i recapiti amministrativi. Nessuna scrittura su Marta. Nessun sistema di messaggistica parallelo.

L'applicazione inserisce un incidente e una riga di outbox nella stessa transazione PostgreSQL se SHIELD_MARTA_ENABLED=1. Il worker seleziona con SKIP LOCKED, massimo 25 per ciclo. Primo errore interrompe il lotto. Ritardi 30, 60, 120, 240 e 480 secondi, poi al sesto errore intervento manuale. Idempotency-Key basata su UUID, deduplicazione per oggetto, motivo, attore e finestra di 15 minuti. Gli eventi di file distinti restano distinti. La consegna può ripetersi dopo un errore di commit e richiede deduplica anche a valle.

| Livello | Eventi con prefisso SHIELD_ |
|---|---|
| P1 | DOMAIN_REPUTATION_ALERT, minaccia confermata su QR attivo durante riesame, nessun feed reale |
| P2 | MALWARE_DETECTED, PHISHING_DETECTED, QR_BLOCKED, ACCOUNT_ABUSE, CLAMAV_OFFLINE, SIGNATURES_OUTDATED, REPUTATION_SERVICE_DOWN, SCAN_QUEUE_OVERLOAD |
| P3 | UPLOAD_REJECTED, UPLOAD_QUARANTINED, URL_SUSPICIOUS |
| P4 | SECURITY_RECOVERED, ADMIN_REVIEW |

La busta contiene data ISO con fuso del database, identificatori tecnici, servizio, ambiente, tenant pseudonimizzato con HMAC, stato, codici interni, azioni, percorso admin e correlazione. Nessun documento, URL utente, testo della segnalazione o credenziale. I servizi riceventi devono trattare i campi come dati.

Test isolato con mTLS su loopback, certificato temporaneo e conferma HTTP 202. Per un ambiente aziendale di prova usare solo URL HTTPS autorizzato SHIELD_MARTA_TEST_URL e riferimenti a certificati SHIELD_CERT, SHIELD_KEY, SHIELD_CA. Segreto SHIELD_PSEUDONYM_KEY di almeno 32 byte tramite secret store. Il trasporto rifiuta ambienti diversi da test e staging. SHIELD_WORKLIST_PATH accetta percorsi interni sotto /marta/. SHIELD_NOTIFICATIONS_ENABLED è riservato. Nessun invio WhatsApp o email implementato. Un'eventuale attivazione spetta ai canali autorizzati di Marta, con mapping P1/P2 e test di soppressione ripetizioni.

Seconda prova con funzioni Worklist estratte e confrontate con la copia installata, database PostgreSQL minimo separato e ricevitore di laboratorio con mTLS. Due POST dello stesso evento sintetico, una riga persistente, una voce BLOCKED riletta da list_daily_worklist, external_effects falso. Il ricevitore scrive esclusivamente nel database sintetico. Nessuna chiamata alla Control Room aziendale. Il codice privato di Marta resta fuori dal repository.
