# Collaudo • 28 dicembre 2026

40 PASS nel perimetro sintetico indicato. I controlli parziali e simulati non attestano un ambiente aziendale completo. Solo dati sintetici. Nessun dispositivo fisico.

| ID | Prova | Atteso | Osservato | Stato | Evidenza |
|---|---|---|---|---|---|
|01|JPEG|CLEAN|Immagine 640×480 accettata|PASS|QA uploads|
|02|PNG|CLEAN|Immagine e multipart accettati|PASS|QA uploads e multipart|
|03|PDF statico|CLEAN|Documento ReportLab validato nel sottoprocesso|PASS|QA uploads|
|04|Formato escluso|Rifiuto|SVG escluso|PASS|test_reject|
|05|Estensione incoerente|Rifiuto|PNG dichiarato JPEG rifiutato|PASS|test_reject|
|06|Oltre soglia|413|21 MiB rifiutati|PASS|test_size|
|07|Corruzione|Rifiuto|PNG invalido respinto|PASS|test_reject e multipart|
|08|EICAR isolato|Rilevamento|Eicar-Test-Signature via INSTREAM in memoria|PASS|QA uploads e log daemon|
|09|Scanner irraggiungibile|503|Errore simulato con file privato|PASS|QA uploads|
|10|Firme scadute|Sospensione|Errore di età simulato, file trattenuto|PASS|QA uploads|
|11|Timeout|503|Timeout simulato, nessun inoltro al gestore|PASS|QA multipart|
|12|Quarantena|Nessuna lettura pubblica|Storage privato 0700 e handler upload 404, proxy esterno escluso dal test|PASS|QA multipart|
|13|URL sintetico|VERIFIED|Approvazione esatta locale|PASS|test_reputation|
|14|Phishing simulato|BLOCKED|Risposta sintetica SOCIAL_ENGINEERING bloccata|PASS|test_lookup_fixture|
|15|Redirect simulati|Stop su minaccia o ciclo|Blocco privato e HIGH_RISK sui cicli|PASS|test_reputation|
|16|Destinazioni private|Nessuna richiesta|IPv4, IPv6, metadata e localhost rifiutati prima del provider|PASS|test_private|
|17|Indisponibilità reputazione|UNKNOWN|Nuova destinazione respinta, allarme|PASS|QA decisions|
|18|Modifica QR|Versioni distinte|Due destinazioni sintetiche e successivo rifiuto con payload precedente|PASS|QA decisions e test_shield_enforcement|
|19|Ripristino|Ritorno alla versione consentita|Ripristino registrato, nuova richiesta negata dopo blocco|PASS|QA decisions|
|20|Isolamento|Negare altro proprietario|Restore con tenant errato negato|PASS|QA decisions|
|21|Blocco selettivo|Solo un QR sospeso|Primo 404 e secondo 302|PASS|QA reputation|
|22|Etichetta attiva|Rendering indipendente|IT ed EN con dati DB simulati, nessuno script o cookie, servizi vietati|PASS|test_wine_continuity|
|23|QR approvato|Continuità entro finestra|Conferma locale mantenuta in guasto, blocco prioritario|PASS|QA decisions|
|24|Marta di test|Evento leggibile in Worklist|Due POST mTLS, una attività BLOCKED riletta dal codice Worklist isolato|PASS|Ricevuta QA 24|
|25|Marta indisponibile|Retry persistente|Errore trasporto simulato, tentativo registrato|PASS|QA outbox|
|26|Recupero|Consegna coda|Otto eventi univoci ricevuti dal mock|PASS|QA outbox|
|27|Deduplica|Una riga logica|Due emissioni restituiscono stesso UUID|PASS|QA outbox|
|28|Ruolo admin|Negare accesso|Gate simulato 403 e dashboard autorizzata, MFA reale fuori prova|PASS|QA interface|
|29|Audit|Operatore e motivo|RESTORE associato ad attore di prova|PASS|QA decisions|
|30|Riavvio|Ripresa servizi|ClamD nuovo processo e VERSION valida, riavvio PG riuscito dopo correzione percorso|PASS|systemd e pg_ctl|
|31|Persistenza|Coda immutata|9 righe pendenti prima e dopo riavvio PostgreSQL|PASS|conteggio SQL|
|32|Rollback sintetico|Ripristino applicazione DB media|Prima e dopo il downgrade, Link attivo 302, sospeso 404, PNG 200, privato 404|PASS|shield_restore_qa.py|
|33|Regressione vino|Etichetta e gate invariati|Rendering sintetico e riciclo superati|PASS|test_public_legacy_recycling_gate e test_wine_continuity|
|34|Biglietti|Suite esistente invariata|Suite di regressione superata con configurazione predefinita|PASS|test_business_cards|
|35|vCard|Generazione contatto|Asserzioni esistenti superate|PASS|test_vcard_downloads_a_contact|
|36|QR e download|Formato e URL|Suite export e download superata|PASS|test_menu_qr_export e test_downloads_use_d_url|
|37|Crediti e abbonamenti|Saldi e regole invariati|Suite pacchetti e prova Link ENFORCE senza addebiti|PASS|test_annual_packages e test_shield_enforcement|
|38|Apertura mobile|Pagina QR leggibile|Mini-pagina generata dal resolver con record sintetico e servita offline|PASS|shield_mobile.py|
|39|Android e iPhone|Nessuna eccedenza orizzontale|Pixel 7 Chromium e iPhone 13 WebKit emulati, zero pixel di eccedenza, dispositivi reali SKIPPED|PASS|shield_mobile.py|
|40|Log minimizzati|Nessun dato sensibile nei campioni|Controllo buste e ispezione messaggi di blocco senza file, URL o credenziali, log completi di filiera esclusi|PASS|QA outbox e log laboratorio|

## Esecuzione ripetibile

* Linux isolato, Python 3.12, dipendenze requirements e pytest, PostgreSQL 16 solo loopback. APP_ENV=test e PYTHONPATH nella radice del progetto. Per CI, QRFACILE_TEST_DATABASE_URL deve indicare un database locale usa e getta con prefisso qrfacile_test_. Le fixture ricreano lo schema. Non usare dati aziendali. Eseguire python -m pytest -q.
* Creare separatamente DB vuoto shield_synthetic su loopback porta 55439, ruolo di laboratorio qa e schema nuovo a ogni prova. Predisporre socket e cartella privata come in 04. Definire SHIELD_ISOLATED_QA=1, SHIELD_PRIVATE_DIR, SHIELD_SOCKET, TMPDIR e lanciare python scripts/shield_qa.py dalla radice nel laboratorio. Genera dashboard sintetica nella directory superiore. EICAR solo in memoria nel guest isolato. Eseguire python scripts/shield_tls_qa.py con OpenSSL e python scripts/shield_mobile.py percorso/dashboard.html in ambiente test dotato di Playwright, Chrome e WebKit.
* Evidenze puntuali: [CI su a625f94](https://github.com/acaporaso75-del/qrfacile/actions/runs/52228306198) 1.517 test e 4 subtest, inclusi audit dipendenze e segreti. La revisione successiva af4f81f ha superato 21 casi mirati Linux, compreso il nuovo test Link integrato, oltre allo script con ClamD e al trasporto TLS. Consultare lo stato CI della PR per eventuali commit successivi.
* Correzioni: ripetute le tre prove Git inizialmente fallite su archivio privo di indice, 1.514 test e 4 subtest passati sulla revisione intermedia Linux. Su Windows ripetizione mirata 91 test superati e 2 integrazioni saltate senza DSN, 4 subtest. Sostituito il daemon del solo laboratorio con ramo compatibile. Per pg_ctl usare percorso assoluto dopo il primo riavvio fallito con directory relativa. Ottimizzazione letture descritta in 10.
 * Storico limitato a una copia PNG sintetica. Esito clean=1, rejected=0, errors=0. Nessun file cliente o BLOB pregresso ispezionato.

Le righe 24 e 32, inizialmente bloccate, sono passate in un secondo ciclo sul perimetro isolato descritto in 06 e 12. Il conteggio è cumulativo. Ricevitore nativo aziendale e ripristino di un backup aziendale restano BLOCKED. Ripetuti anche controlli scadenza, outbox, scansioni, EICAR e multipart con le nuove firme.

## Estensione del collaudo vino e deleghe

24 prove Linux superate su PostgreSQL isolato con tests/test_shield_wine.py e tests/test_shield.py. La matrice dei 40 casi mantiene lo stesso denominatore. Nuove prove su due cantine sintetiche, revoca e limitazione media, anteprima, ruoli e quote del proprietario. Esaminati i due documenti generati attraverso il gestore amministrativo con autenticazione e OTP simulati, secondo fattore POSIX collaudato separatamente. La pagina ASGI ha servito il testo approvato dopo rimozione dei dati nutrizionali di prova. Verificati cambio di lotto, sospensione, conferma obsoleta, recupero della copia precedente e risposta 503 se entrambe le firme non sono valide. Corretto il test del nome per la capitalizzazione applicata dal renderer. Nessuna prova fisica o migrazione aziendale.
