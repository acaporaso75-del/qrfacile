# P0_TENANT_FIX · SEC-001

28 dicembre 2026 · QRFACILE_INDEPENDENT_AUDIT_2026-12-28 · Sprint 0, attività 0.2

[PR #23 in bozza](https://github.com/acaporaso75-del/qrfacile/pull/23) sul ramo `codex/s0-tenant-isolation`. Base `main` al commit `65b989ee20538b89f19a8fcedd86bc55210029d3`. Revisione e merge riservati al titolare. Nessun intervento in produzione.

## Evidenze e limiti

- Nel commit di test `2d78d39`, B ha ottenuto HTTP 303 cancellando l’immagine di A. Da una riga e tre file si è passati a zero righe e zero file. Alcuni altri casi RED hanno raggiunto dipendenze fuori dalla fixture ridotta e non dimostrano autonomamente una scrittura.
- Da `de1c950`, il controllo centrale confronta insieme ID della cantina e proprietario. Per le deleghe usa il permesso richiesto in studio_clients e passa il ruolo effettivo studio ai successivi controlli, senza cambiare la sessione. Le ACL più restrittive e il contesto amministrativo restano in vigore.
- Il controllo della pagina da solo non copriva i file. Su staging con `de1c950` la miniatura di una bozza sintetica di A era ancora leggibile da B con HTTP 200. I due test in `087615a` lo confermano sia con mount statico sia con router di fallback. La correzione in `0fcbde6` protegge anche GET e HEAD. Solo miniature e immagini ottimizzate registrate per il QR attivo restano pubbliche tra i file wine_assets. Per labels serve il permesso di lettura dell’etichetta. Le copie già memorizzate da cache esterne non sono state invalidate.
## Copertura integrale delle autorizzazioni · PR #23

L’[inventario](tenant-routes-inventory.md) copre **266 combinazioni di metodo e percorso**. Alle 19 già provate con cinque ruoli si aggiungono le 124 prima verificate solo con B e le 123 prima senza prova mirata. Ogni combinazione è ora provata con sette profili, per un totale di **1.862 casi HTTP**. Un test aggiuntivo verifica la corrispondenza fra OpenAPI, inventario e [matrice dei permessi](../../tests/tenant_permissions.tsv). La CI esegue [la matrice](../../tests/test_tenant_matrix.py) sia nella suite completa sia nel passaggio SEC-001.

| Profilo sintetico | Regola nello scenario | Ammessi su 226 protette | Respinti o senza effetto | Pubbliche |
|---|---|---:|---:|---:|
| A | Proprietario della cantina 11 | 188 | 38 | 40 |
| B | Proprietario della cantina 22 | 44 | 182 | 40 |
| S | Studio su 11, lettura e creazione, ACL etichetta in lettura, destinatario dell’invito | 93 | 133 | 40 |
| C | Collaboratore su 11, lettura e modifica, ACL anche media ed export | 101 | 125 | 40 |
| D | Admin, contesto attivo 11 | 164 | 62 | 40 |
| U | Business senza legami con 11 | 27 | 199 | 40 |
| Anonimo | Nessuna sessione | 0 | 226 | 40 |

Le 44 ammissioni di B riguardano operazioni disponibili al suo ruolo o alla propria sessione. Nei cinque casi contrassegnati con `account` si controlla anche la cantina risolta dal gestore per logo, impostazioni e invito studio. Per B deve risultare 22 anche quando la richiesta contiene 11. Anche l’admin è soggetto ai vincoli personali su ordini, inviti e moduli privati. Le rotte pubbliche verificano il comportamento atteso per tutti, comprese bozze indisponibili, inviti con token, redirect, registrazioni con dati non validi e webhook senza firma.

Le prove usano router FastAPI, identità sintetiche iniettate, funzionalità opzionali abilitate e tabelle temporanee PostgreSQL. Il test controlla la rotta effettivamente selezionata. Il GET di invito studio raggiunge il gestore tipizzato, quindi la prova richiama anche il router storico separatamente. Ogni richiesta ha una transazione con rollback. I dinieghi confrontano le righe e il contenuto dei file di prova. Per PayPal si usa anche una firma di annullamento valida e si verifica che solo A cambi lo stato dell’ordine, pur ricevendo tutti gli utenti autenticati un redirect. Per il pacchetto consigliato l’admin riceve un redirect con errore. L’anonimo viene rinviato al login oppure riceve 403 sui file.

La copertura riguarda l’autorizzazione. Dove basta il ruolo, la prova si ferma dopo il controllo di ruolo. Dove conta la risorsa, verifica la proprietà, la delega o l’ACL fino al passaggio protetto oppure controlla la risposta finale. La cancellazione immagine è provata anche negli effetti dalla suite originaria. Non sono stati eseguiti pagamenti o invii reali. Questa estensione modifica soltanto test, CI e documentazione. Il collaudo di staging riportato sotto resta riferito alla release applicativa `0fcbde6`.

## 27 combinazioni con controlli modificati

| Ambito | Numero | Intervento |
|---|---:|---|
| Immagini e conformità vino | 7 | Controllo proprietà centrale per pagina, upload, cancellazione, ingredienti, allergeni e salvataggio |
| Creazione lotto, etichetta e anagrafica | 3 | Verifica prima di creare o addebitare. Anagrafica estranea rifiutata |
| Formati GS1 | 5 | Verifica sulla cantina indicata, inclusi template e import |
| Moduli nuovo lotto e anagrafica | 2 | Controllo anche in GET |
| Hub vino e gestione etichetta | 2 | Verifica prima dei redirect per scheda e invito |
| Clonazione, ricerca e PDF multiplo | 3 | Verifica origine o filtro esplicito |
| Export compatibile e invio tipografia | 3 | ACL di esportazione prima del redirect, del modulo e dell’invio |
| File diretti | 2 | GET e HEAD con controllo prima della lettura e cache privata per i file riservati |

Il conteggio riguarda i controlli modificati, non 27 violazioni riprodotte. I due gestori di caricamento statico e fallback contano una volta per metodo. Il conteggio esclude gli effetti indiretti della normalizzazione del ruolo.

## Verifica retrospettiva riservata al titolare

Lo script [check_cross_tenant_changes.py](../../scripts/check_cross_tenant_changes.py) non è stato eseguito. Il titolare può eseguirlo con `python scripts/check_cross_tenant_changes.py` in un ambiente protetto con `DATABASE_URL` già impostata e utenza di sola lettura. Non inserire la stringa di connessione nella riga di comando.

La transazione è di sola lettura. Il risultato aggrega le sei tabelle richieste per fonte, senza stampare nomi, email, indirizzi o metadati. Non sommare fonti sovrapposte. Un autore diverso dal proprietario attuale può essere un amministratore o un delegato legittimo. Il campo user_id di credit_ledger indica il conto, non prova chi ha agito. Il collegamento dei crediti usa il riferimento al lotto. Sono escluse le righe già cancellate e le azioni senza corrispondenza tra tipo di entità, chiave semplice e azione di modifica nota. Un risultato vuoto non esclude accessi impropri.

## Verbale di staging · 28 dicembre 2026, Europe/Rome

Il servizio di staging usa una release applicativa separata dal checkout della directory di lavoro. Prima del primo aggiornamento sono stati confrontati i 220 sorgenti Python con la base di main. Per ciascun deploy è stata preparata una copia separata della release attiva con la sola differenza applicativa del ramo, verificata contro i 220 file del commit destinazione. Nessuna migrazione e nessuna modifica in produzione.

| Passaggio | Prima | Dopo | Backup verificato |
|---|---|---|---|
| 1 | `65b989e` | `de1c950` | `sec001-20261228-073612` |
| 2 | `de1c950` | `0fcbde6` | `sec001-20261228-074515` |

Per entrambi i backup sono stati controllati il database di staging, l’elenco del dump, la lettura completa con pg_restore verso il dispositivo nullo, la leggibilità del tar e i checksum SHA-256 prima del cambio. Il tar comprende applicazione, upload e configurazione del servizio. Verifica di integrità senza prova di ripristino. Le release precedenti e la configurazione per il ripristino sono conservate sul server. In caso di regressione, ripristinare il drop-in salvato della release precedente, ricaricare systemd, riavviare solo il servizio di staging e verificare ambiente e SHA tramite healthz. Il ritorno a de1c950 riaprirebbe l’accesso diretto ai file delle bozze.

La prima prova ha ottenuto 10 rifiuti su 10 nelle pagine e nei form. Il controllo aggiuntivo della miniatura ha riprodotto HTTP 200 da B, corretto nel secondo deploy. Un primo tentativo di verifica del secondo deploy si è interrotto per una variabile riutilizzata nello script di collaudo. Sono state rimosse e ricontrollate le sole fixture di quel tentativo, poi la prova è stata ripetuta integralmente.

### Risultato finale alle 07:48

`/healthz` ha confermato staging, OK e release `0fcbde65ceac5817428cca2ba4ee3af00325eeed`. Richieste HTTP al servizio locale di staging, senza seguire i redirect e senza passare attraverso cache o proxy esterni. Due account cantina sintetici, login separati, lotto in bozza di A. Nessun dato di clienti usato nelle prove.

| Soggetto | Operazione | Risultato |
|---|---|---|
| A | Login, creazione anagrafica, pagina immagini, upload | 303, 303 con riga confermata, 200, 303 con una riga e tre file |
| B | Moduli anagrafica, lotto ed etichetta, scheda immagini via tab, pagina immagini, pagina conformità | 6 GET su 6 con 403 |
| B | Cancellazione, upload, ingrediente, allergene, salvataggio, creazione lotto con anagrafica valida di A, nuova anagrafica, etichetta | 8 POST su 8 con 403 |
| B e anonimo | Originale, ottimizzata e miniatura della bozza, GET e HEAD | 6 su 6 con 403 per ciascun soggetto |
| A | Stessi file GET e HEAD | 6 su 6 con 200 e no-store, hash corretti sui GET |
| A | Cancellazione | 303, zero righe immagine e zero file |

Per ogni tentativo di B sono stati confrontati gli hash dei tre file e le righe sintetiche in wine_assets, wine_ingredients, wine_allergens, wine_nutrition, wine_recycle_items, wine_meta, wine_labels, qr_wines, qr_items, wines_master e credit_ledger. Nessuna variazione. Account, sessioni, risorse e file di prova rimossi. Ricontrollo finale senza account residui del collaudo.

### Automazione della release di staging

[CI della release](https://github.com/acaporaso75-del/qrfacile/actions/runs/52241925772) con PostgreSQL 16 superata. Suite completa di 1.654 test e 4 sottotest. Seconda esecuzione dedicata di 157 test SEC-001, tutti superati. Esecuzione locale prevista con `QRFACILE_TEST_DATABASE_URL` sul solo database locale di test e `pytest -q -p no:cacheprovider`. Lo script retrospettivo non fa parte delle prove.

### Verifica della matrice estesa

La [CI del commit 37cd4f2](https://github.com/acaporaso75-del/qrfacile/actions/runs/52245086192) ha superato 3.517 test nella suite completa e 2.020 nella ripetizione dedicata a SEC-001, composta dai 157 test precedenti e dai 1.863 nuovi. I conteggi delle due esecuzioni si sovrappongono. Dopo aver rafforzato i cinque casi `account`, la matrice locale ha superato nuovamente tutti i 1.863 test con PostgreSQL 16. I [controlli della PR](https://github.com/acaporaso75-del/qrfacile/pull/23/checks) riportano l’esito sul commit corrente.
