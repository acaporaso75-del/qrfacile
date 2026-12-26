# QRFacile · consegna tecnica Enolab

Un’applicazione e un database PostgreSQL per ambiente. Gli account restano comuni. Ogni modulo mantiene percorsi, autorizzazioni e dati propri. Il laboratorio usa solo dati sintetici.

| Area | Ingresso | Verifica di accettazione |
|---|---|---|
| Wine | /app/dashboard | Confrontare le etichette multilingua prima e dopo. Nessun messaggio promozionale nelle schede normative. |
| Link | /app/link | Verificare anche la catena storica /e/ → /d/ e la destinazione codificata senza seguirla. |
| Marketing | /app/marketing | Conservare la data iniziale della beta di 90 giorni. Verificare scadenza, sospensione e accesso proprietario. |
| Biglietti | /app/business-cards | Separare bozza e pubblicato. Verificare deleghe, VCF, PDF e stabilità del QR. |
| Menù | /app/menu | Sei sezioni di dodici piatti. Controllare prezzi, allergeni dichiarati, traduzione e QR dopo una modifica. |
| Eventi | /app/events | Provare programma, inviti monouso e conferma simultanea. L’organizzatore conserva il codice mostrato una sola volta. |
| Quiz | /app/quiz | Provare risposte complete e incomplete. Non registrare identità o punteggi degli utenti. |
| Magazzino | /app/warehouse | Solo proprietario autenticato. Controllare causale, giacenza, doppio invio e scarico concorrente. |

## Ciclo di verifica

1. Registrare base Git, differenze e configurazione senza segreti. Eseguire i test in una copia isolata Linux con Python 3.12 e PostgreSQL 16. Verificare host di loopback, porta, utente e directory del cluster. Usare un database nuovo qrfacile_test_* dedicato. La suite ricrea lo schema. Non utilizzare dati aziendali.
2. Seguire .github/workflows/compliance-ci.yml. Richiedere esito positivo per ogni comando, compresi provenienza Pillow, audit OSV rigoroso, segreti, pytest, controllo transazioni e parsing SQL. Registrare i test saltati. Conservare il primo errore, aggiungere un test mirato, correggere e ripetere la suite.
3. Per la prova HTTPS usare un secondo database sintetico. Sullo schema di base verificare le migrazioni additive per biglietti, team, marketing, GS1, vertical_modules_base, vertical_editors e vertical_operations in ordine. Ripeterle e verificare gli indici. Non applicare in blocco a database esistenti.
4. Abilitare solo nel laboratorio i moduli da provare. Per Link, Menù, Eventi, Quiz e Magazzino usare gli interruttori in /admin/modules. Lasciare disattivate le vendite. Verificare sia proprietario sia altro utente, CSRF, anteprima, pubblicazione, accesso anonimo, QR PNG, SVG e PDF. Confrontare dati Wine e contabili. Non chiamare servizi reali.
5. Bloccare la consegna operativa se cambiano URL già stampati, transazioni, permessi, prove obbligatorie o se manca il ripristino. Conservare evidenze separate per simulazioni, dispositivi fisici e servizi esterni.

## Rilascio e ripristino

Solo dopo autorizzazione, confrontare con gli SHA realmente installati, verificare spazio libero e ripristinare un backup in isolamento. Provare le sole differenze necessarie in staging. Controllare i QR storici prima e dopo con scripts/check_historic_qr.py. Conservare le date di beta e i file caricati. Non abilitare prezzi o rinnovi automaticamente.

In caso di errore sospendere le nuove scritture interessate, mantenere la risoluzione dei QR pubblicati e tornare alla build compatibile precedente con la sua configurazione. Non rimuovere colonne o dati. Se la build precedente non supporta i nuovi QR, mantenere attivi i percorsi di lettura compatibili e fermare il rilascio. Ripetere i controlli HTTP, permessi, QR e saldi. Un ripristino dati richiede autorizzazione separata e riconciliazione delle scritture successive.
