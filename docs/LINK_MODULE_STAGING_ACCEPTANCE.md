# QRFacile Link — collaudo su staging

Branch: `claude/qrfacile-link-module` (separato dal rilascio Wine, PR #12).
Esegue: Codex su staging (192.168.1.139 / DB 192.168.1.143). **Nessuna azione in
produzione.** Segreti mai stampati. Ogni punto: PASS / FAIL con evidenza breve.
La checklist non autorizza il deploy: il candidato Link non va usato per
sostituire lo staging Wine. Vedere [candidato e prossimo gate](#candidato-link-e-prossimo-gate).

## 0. Prima di tutto
- [ ] Backup DB staging (dump) e tag del commit attuale di staging.
- [ ] Deploy del branch su staging con `scripts/deploy_staging.sh`.
- [ ] Migrazione: `psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -f sql/2026_vertical_modules_base.sql`
      due volte (idempotente). Verificare: 4 switch tutti `false`, righe `qr_type='external'`
      con `module='link'` e `payload.type='link'`.
- [ ] Verificare che `qr_items.status` accetti il valore `sospesa` (nessun vincolo CHECK che lo rifiuti).
- [ ] `python scripts/check_sql_transactions.py`, `pytest -q` sul server: verdi.

## 1. Switch spento = nulla cambia
- [ ] `/`, `/link`, `/pricing`: Link "In arrivo", nessun prezzo Link, nessun link a `/register-business`.
- [ ] `/app/link` → 404 per un utente non admin.
- [ ] `/register-business` → 200 con la spiegazione e senza modulo; un invio (POST) → 303 alla stessa pagina,
      senza creare alcun account.
- [ ] QR Link beta già stampati: `/d/<slug>` → 302 alla destinazione; `/e/<slug>` beta → 301 a `/d/`.
      Chi prepara il collaudo deve ritrovare entrambe le tappe del vecchio
      QR prima e dopo la migrazione, usando i gestori reali e una base
      PostgreSQL isolata con uno slug fittizio. Non seguire l'URL esterno e
      non toccare né contare i QR reali. Questo completa la regressione
      locale della catena; non sostituisce il controllo su staging.
      Evidenza locale del 2026-12-09: i gestori effettivi restituiscono
      `/e/AAA` → 301 `/d/AAA` → 302 alla stessa destinazione fittizia,
      prima e dopo due applicazioni della migrazione. Connessioni dei
      lettori in sola lettura. 1 integrazione passata su PostgreSQL 16.16
      a `127.0.0.1`; base di prova rimossa, cluster fermato.
- [ ] `python scripts/check_historic_qr.py --base-url http://127.0.0.1:8001` →
      `HISTORIC_QR_OK`, con `link=N/broken=0`.
      Controllo locale del candidato (base `5ed3c53`): chi verifica un QR
      Link già stampato deve sapere se il redirect porta proprio alla
      destinazione salvata, non semplicemente se riceve un 302. Confrontare
      `Location` per Link Diretto e beta, senza seguire il redirect e senza
      riportare gli URL. Verificare su loopback un 302 corretto e uno verso
      una pagina diversa, e su PostgreSQL isolato estrarre il solo indirizzo
      del tipo Link. Fuori ambito: nuovi probe su staging o produzione,
      verifica dei siti di destinazione e cambi alle risposte delle pagine.
      Evidenza locale del 2026-12-09: un 302 diretto alla pagina sbagliata
      ora conta come rotto, così come una risposta 200 al posto del redirect
      o un `Location` assente. Redirect corretto, PDF e letture Wine/legacy
      conservano il comportamento atteso. Il server di prova su loopback
      ha ricevuto solo la richiesta al QR; JSON/output non contengono il
      valore di `Location` né la destinazione salvata. 15 test mirati e 3
      integrazioni su PostgreSQL 16.16 isolato passati, compreso il cambio
      destinazione sullo stesso QR. Compilazione e audit verdi. Nessuna
      casella di accettazione staging chiusa in questa prova.

## 2. Switch `link` acceso (da `/admin/modules`)
- [ ] Home: card "Link Diretto" Attivo; `/link` con CTA "Crea il tuo account gratuito"; `/pricing` con "€ 29 IVA inclusa".
- [ ] Registrazione `/register-business` → mail di verifica → primo login → atterra su "I miei moduli" (`/app/start`) con Wine "Da attivare" e Link; scelto Link, il login successivo porta diretto a `/app/link`.
- [ ] Account Azienda → "Attiva Wine" → nome cantina → dashboard vino con 3 QR vino gratuiti; Link resta utilizzabile; ripetere l'attivazione non crea una seconda cantina né altri crediti.
- [ ] Verificare che `wineries` accetti una riga con solo owner_user_id, name, billing_country, created_at (nessun NOT NULL che lo impedisca).
- [ ] Cantina esistente: dopo il login continua ad atterrare sulla dashboard vino; da "Menu" apre Link e lo ritrova al login successivo.
- [ ] Primo accesso: modulo di accettazione condizioni Link; senza spunta non si prosegue.
- [ ] Sidebar account Azienda: solo "I miei QR", "Crediti", "Dati di fatturazione"; nessuna voce vino.
- [ ] Crea 3 QR gratis (Link, PDF, Mini-pagina); il 4° senza crediti → pagina Crediti.
- [ ] Prima bozza: il gestore che ha appena creato un QR senza contenuto vede
      «Compila il contenuto» e raggiunge il modulo già aperto per il tipo scelto,
      non «Pubblica». Dopo aver salvato un contenuto completo può provarlo,
      pubblicarlo e scaricare lo stesso QR. Verificare su browser locale a
      320 px: bozza non pubblica, anteprima, pubblicazione e PNG decodificato.
      Fuori ambito: registrazione, acquisti e modifiche ai controlli del server.
      Evidenza locale nella modifica che aggiorna questo punto (base `fff236c`):
      Chrome headless, route FastAPI su loopback, account e DB simulati.
      Invio sul link alla scheda e Tab raggiungono il campo; /d/ resta 404 in
      bozza anche dopo l'anteprima, poi 302 verso il listino fittizio. PNG
      decodificato sullo stesso /d/, identico prima e dopo Pubblica.
      Nessuno scorrimento orizzontale a 320 px; axe 4.10.2 senza violazioni
      sulla scheda pubblicata. 33 test di regressione + 1 prova browser superati;
      PostgreSQL reale, telefono reale e staging non collaudati qui.
- [ ] Bozza Link: «Apri il link salvato» apre la destinazione in una nuova scheda
      senza passare da `/d/` né incrementare le scansioni. In bozza `/d/<slug>`
      resta 404. Il pulsante non compare se l'indirizzo manca, non è valido o
      il tipo in uso non è Link. Copertura locale: `tests/test_link_draft_preview.py`
      e `tests/test_module_public_resolver.py`. Verifica staging ancora da eseguire.
- [ ] Link: `javascript:` rifiutato; URL valido → pubblica → "Prova il QR" apre la destinazione.
- [ ] Cambia la destinazione di un QR Link già pubblicato: lo stesso PNG
      esportato prima della modifica apre la nuova destinazione senza ristampa.
      Nessun nuovo QR o addebito; indirizzo e stato pubblicato restano invariati.
      Prova locale del 2026-12-08 (Europe/Rome): PostgreSQL 16.16 isolato,
      redirect 302 dalla prima alla seconda destinazione di prova sullo stesso
      indirizzo `/d/`, decodifica del PNG e riesportazione identica byte per byte.
      25 test mirati passati, inclusa la regressione in `tests/test_link_app_area.py`.
      Non è una verifica su staging.
- [ ] `/uploads/modules/...` risponde 404: PDF e loghi si aprono solo da `/d/<slug>` (e `/d/<slug>/logo`) finché il QR è attivo.
- [ ] PDF: file non PDF rinominato `.pdf` rifiutato; PDF > 10 MB rifiutato; PDF valido si apre inline.
- [ ] Bozza PDF: chi ha salvato il listino apre «Anteprima del PDF» nell'area
      riservata e controlla che sia il documento giusto prima di pubblicare.
      La prova non cambia lo stato, non passa dal QR pubblico e non registra
      scansioni. Un altro account non può aprirla. Anteprima non disponibile
      per file mancanti, QR sospesi o PDF conservati come tipo non in uso.
      Evidenza locale su Link: `tests/test_link_draft_preview.py` verifica
      il PDF inline reale, l'accesso e il rifiuto dei file di un altro QR.
      41 test mirati passati in locale; casella staging ancora aperta.
- [ ] Recupero del PDF di una bozza: se il documento salvato non è più
      disponibile, il gestore vede l'invito a ricaricarlo e non può pubblicare
      un QR che non si apre. Carica il listino, controlla il PDF in anteprima,
      pubblica e sostituisce il listino: lo stesso QR serve il nuovo PDF.
      Verificare su browser locale a 320 px il blocco sia nella scheda sia lato
      server, il PDF inline e il PNG invariato. Nessuna modifica a QR esistenti,
      listino commerciale, risolutore pubblico o file fuori dal collaudo.
      Evidenza locale nella modifica che aggiorna questo punto (base `1384e63`):
      i file mancanti o vuoti non si possono aprire in anteprima o pubblicare.
      Chrome headless a 320 px, route FastAPI su loopback, account e DB simulati:
      404 in bozza, PDF inline 200 dopo il caricamento in area riservata e
      /d/ 200 dopo Pubblica. Un upload non PDF lascia il documento precedente;
      un PDF sostitutivo serve i nuovi byte dallo stesso /d/, con PNG identico.
      Nessun overflow o violazione axe 4.10.2 nella scheda; 56 test superati,
      inclusa la prova browser. Lettore PDF del telefono reale non collaudato.
- [ ] Mini-pagina: titolo obbligatorio; pulsanti tel/WhatsApp/email/mappa/sito corretti; testo con `<script>` mostrato come testo; nessun `<script>` nella pagina pubblica.
- [ ] Bozza Mini-pagina: chi l'ha salvata controlla titolo, testo, pulsanti e
      logo con «Anteprima della mini-pagina», senza pubblicare né contare
      scansioni. Pagina e logo non sono accessibili a un altro account e
      l'anteprima non si apre più se la bozza viene pubblicata, sospesa o
      passa a un altro tipo. Il percorso pubblico rimane distinto.
      Evidenza locale: `tests/test_link_draft_preview.py` verifica il rendering,
      il PNG del logo e i controlli di accesso; 53 test mirati passati.
      Collaudo staging e telefono reale ancora aperti.
- [ ] Mini-pagina da telefono: il gestore carica un logo, salva titolo, testo
      e pulsante, poi apre l'anteprima e pubblica. Chi scansiona lo stesso QR
      legge titolo e testo per intero senza scorrere in orizzontale, anche
      con parole molto lunghe. Verificare a 320 px il logo, il passaggio da
      anteprima riservata a pagina pubblica e il focus sul pulsante.
      Fuori ambito: collegamenti esterni reali, cambio del file originale o
      dei dati pubblicati, staging e attivazione del modulo.
      Evidenza locale nella modifica che aggiorna questo punto (base `6c0b073`):
      Chrome headless, route FastAPI su loopback, account e DB simulati.
      A 320 px anteprima e pagina pubblica passano da 2171 a 320 px.
      Logo reale di prova: 403 per altro account, 404 sul QR in bozza,
      200 e stessi byte dopo Pubblica; anteprima privata non più accessibile.
      PNG del QR decodificato e identico, focus visibile sul pulsante e axe
      4.10.2 senza violazioni nella pagina pubblica. Il file temporaneo
      dell'upload viene chiuso sia su successo sia su errore di validazione.
      67 test mirati superati (incluso il browser), 3 integrazioni escluse.
- [ ] Nuovi tipi, uno per uno, da telefono vero (iPhone e Android):
      Biglietto da visita → "Aggiungi contatto"; Wi-Fi → pagina con rete e password + "QR Wi-Fi diretto" scaricato che collega da solo;
      Recensioni → pagina di recensione Google; WhatsApp → chat con messaggio già scritto;
      Galleria → foto visibili da `/d/<slug>/a/img-N`, foto non immagine rifiutata, 13ª foto rifiutata;
      Evento → "Aggiungi al calendario" apre il file .ics con data e ora giuste (Europe/Rome).
- [ ] Bozza Galleria: chi gestisce un'attività salva titolo, foto e link ai
      video e apre «Anteprima della galleria» per controllare ordine e contenuti.
      La pagina e le foto sono riservate, disponibili solo per la bozza in uso.
      Verificare anteprima, foto PNG, accesso da un altro account e passaggio a
      un altro tipo o a Pubblica. Nessun cambio a `/d/`, stato o statistiche;
      niente video incorporati o verifiche su siti esterni.
      Evidenza locale nella modifica che aggiunge questo punto (base `de7bfc6`,
      `APP_ENV=test`): anteprima 200 e PNG verificato byte per byte; altro account
      403, foto estranea o bozza non in uso 404. Le letture non scrivono sul DB.
      56 test mirati passati, 14 integrazioni escluse. Restano staging e telefono reale.
- [ ] Cambio tipo (Link → PDF → Link): il link precedente è ancora compilato.
- [ ] Cambio incompleto dopo la stampa: chi gestisce un QR pubblicato prova
      a passare a una Galleria senza foto o video, oppure toglie l'ultimo
      elemento. Il salvataggio spiega cosa manca e lo stesso QR continua a
      mostrare il contenuto precedente. Dopo aver aggiunto un elemento valido,
      il salvataggio aggiorna quel QR senza ristampa. Una bozza incompleta resta
      salvabile, non pubblicabile. Verificare anche che il file precedente
      non venga rimosso; nessuna modifica a QR, crediti o regole di pubblicazione.
      Evidenza locale nella modifica che aggiorna questo punto (base `2ec7c80`,
      dati fittizi, DB simulato): errore senza UPDATE, destinazione 302 o foto
      PNG 200 invariata; con contenuto completo lo stesso slug serve la Galleria
      200. Bozza incompleta salvata ma non pubblicabile. Entrambi i percorsi
      di scrittura richiedono il lock della riga. 50 test mirati passati,
      2 integrazioni escluse; verifica con PostgreSQL reale e staging aperta.
- [ ] Galleria con foto salvata ma non più disponibile (base `3feb3cb`):
      il gestore vede quale foto togliere o ricaricare. Una bozza con il
      riferimento rotto non si apre in anteprima e non si pubblica; il
      passaggio di un QR già stampato da Link alla galleria non deve
      togliere la destinazione funzionante. Rimuovendo il riferimento e
      caricando una foto fittizia, si apre la galleria dallo stesso QR.
      Verificare su PostgreSQL locale isolato il cambio rifiutato, il 302
      conservato, il recupero e il PNG identico. Nessuna foto di clienti,
      nessuna richiesta ai video esterni, nessuna prova su staging.
      Evidenza locale del 2026-12-09: la prova prima della correzione
      mostrava ancora «Pubblica» con la foto mancante. Ora foto assente o
      vuota: anteprima 404 e pubblicazione rifiutata. Sul QR attivo la foto
      non disponibile è indicata col numero originale, senza salvare nuovi
      file finché manca una foto mantenuta. Su PostgreSQL 16.16 isolato il
      302 resta invariato; tolto il riferimento e caricata la sostituzione,
      galleria e foto rispondono 200, stesso PNG e nessun addebito o contatore.
      61 test mirati, 2 integrazioni, compilazione e audit passati. Base di
      test rimossa e cluster fermato; la casella staging resta aperta.
- [ ] Cambio tipo su un QR pubblicato (Mini-pagina → Link → Mini-pagina):
      lo stesso QR apre il contenuto in uso. Il logo non risponde più
      all'indirizzo pubblico durante l'uso del Link, ma resta salvato e torna
      visibile riattivando la Mini-pagina, senza ricaricarlo.
      Regressione locale `test_minipage_logo_is_served_through_the_resolver`:
      stesso slug, redirect 302 per il Link e risposte 200 → 404 → 200 per il logo;
      il file resta presente. Collaudo staging da eseguire.
- [ ] Download PNG/SVG/PDF: il QR contiene `https://<host>/d/<slug>`.
- [ ] Statistiche: livello "Solo numero" → 10 scansioni = una riga con `scans=10`; livello "Dettagliate" → righe per ora/dispositivo/lingua; nessuna colonna con IP o user agent (`\d qr_scan_daily`).
- [ ] Utente Cantina: voce sidebar "QR Link" porta a `/app/link`; `/app/new-external` e `/app/external/<id>` reindirizzano.
- [ ] Accesso a QR di un altro utente → 403.

## 3. Accessibilità
- [ ] axe-core 4.10 su `/link`, `/register-business`, `/app/link`, `/app/link/new`, `/app/link/<id>`, `/app/billing-profile`, `/segnala/<slug>`: 0 violazioni serious/critical.
- [ ] Zoom 400 % / 320 px: nessuno scroll orizzontale; tutti i controlli raggiungibili da tastiera con focus visibile.
- [ ] Elenco e scheda QR su schermo stretto: chi gestisce un QR con nome e
      indirizzo lunghi lo ritrova nell'elenco, apre la bozza, legge tutto l'indirizzo
      e raggiunge anteprima e download senza scorrere in orizzontale. Verificare a 320 px
      con CSS reale, dati fittizi, Tab e axe. Nessuna modifica al menu comune,
      al QR esportato, alla pubblicazione o alle regole dei crediti.
      Evidenza locale nella modifica che aggiorna questo punto (base `887eb59`):
      Chrome headless 158 con Playwright e risposte simulate, senza rete esterna.
      A 320 px elenco e scheda passano da 647 e 797 px a 320 px; indirizzo
      completo su tre righe. A 1280 px nessuno scorrimento. Apertura da tastiera
      e focus visibile sui cinque comandi della scheda; axe 4.10.2 WCAG 2.1
      A/AA senza violazioni nelle due viste. 33 test mirati superati
      (32 pytest + 1 browser), 1 integrazione esclusa. Zoom effettivo, telefono
      reale e staging non verificati.

## 4. Acquisto in PayPal **Sandbox** (switch `link_sales_it` acceso)

Sessione separata: eseguire solo con autorizzazione esplicita ai pagamenti
Sandbox. Non cambiare gli switch di vendita durante il collaudo tecnico.

- [ ] Senza profilo di fatturazione → rimando a `/app/billing-profile`.
- [ ] Privato italiano (codice fiscale) → ordine € 29,00; mail Danea con file `.DefXml`:
      `CustomerFiscalCode` valorizzato, `CustomerEInvoiceDestCode` `0000000`, IVA 22 % € 5,23, oggetto con "[TEST SANDBOX - NON FATTURARE]".
- [ ] Azienda italiana (P.IVA + SDI) → € 29,00, IVA 22 %.
- [ ] Cantina con profilo fiscale completo che compra QR Link 10: nessuna richiesta di dati fattura, file Danea con i dati della cantina.
- [ ] Profilo extra-UE con `link_sales_foreign` **spento** → acquisto rifiutato con messaggio chiaro.
- [ ] Con `link_sales_foreign` acceso: extra-UE → € 23,77 senza IVA, nota "non soggetta"; azienda UE con VIES valido → € 23,77 reverse charge.
- [ ] Dopo il pagamento: +10 crediti QR Link nel registro crediti.
- [ ] Riportare `link_sales_foreign` a spento (resta spento fino all'ok del commercialista).

## 5. Segnalazioni
- [ ] `/segnala/<slug>` senza login: invio OK; 6ª segnalazione nella stessa ora non registrata; campo nascosto compilato → nessuna riga.
- [ ] `/admin/abuse-reports`: "Sospendi il QR e chiudi" → QR sospeso (stato `sospesa`), il proprietario non può ripubblicarlo, `/d/<slug>` → 404 con link "Segnala contenuto"; voce in `audit_log`.

## 6. Spegnimento
- [ ] Switch `link` spento → punto 1 di nuovo tutto PASS; i QR `/d/` pubblicati continuano a funzionare.

## Stato locale del flusso base — 2026-12-09

- **Verificato localmente:** dai contenuti in bozza al QR pubblicato, Link
  (`6c0b073`), Mini-pagina (`1384e63`) e PDF (commit del recupero PDF indicato
  sopra). Browser a 320 px, upload fittizi, DB simulato nelle prove
  browser; la continuità del cambio destinazione ha anche l'evidenza isolata
  PostgreSQL del punto 2. Il QR resta invariato nelle tre prove.
- Runtime staging, telefono reale, registrazione con SMTP e gate commerciali
  restano da verificare. Nessuna casella staging è chiusa da una prova locale.

## Candidato Link e prossimo gate

Snapshot GitHub verificato il 2026-12-12.

- **Candidato pubblicato:** `888fc9900c8b0e72efdc7815be30e3799d1cd0fa` su
  `claude/qrfacile-link-module`. [Compliance CI #48994190538](https://github.com/acaporaso75-del/qrfacile/actions/runs/48994190538)
  verde su quello SHA: 764 test passati, nessuno saltato; audit, scansione
  segreti, ShellCheck e controlli SQL verdi. Passano cambio destinazione del
  QR stampato, recupero foto della galleria e lettura del PNG con Starlette
  1.10.0. Il push del ramo Link ora attiva la CI. Non c'è una PR Link aperta.
- **Non verificato:** deploy Link, sessione browser sul runtime staging,
  telefono reale, consegna SMTP e vendite. La CI non autorizza l'attivazione.

Confronto in sola lettura dei rami pubblicati (`git merge-base`,
`git rev-list --left-right --count <base>...<Link>`):

| Possibile base | SHA | Commit solo sulla base | Commit solo su Link |
|---|---|---:|---:|
| `main` | `de0a4f1` | 0 | 385 |
| `staging` | `59cf70a` | 0 | 142 |
| Ramo Wine della PR #12, Draft | `c3c36f1` | 45 | 41 |

Link e Wine hanno base comune `68f4ddf`. Gli otto file modificati da entrambi
i lati riguardano login (`auth_routes.py`), crediti (`billing_ui.py`),
home (`landing_routes.py`), termini (`legal_core.py`), PayPal
(`paypal_ui.py`), listino (`pricing_ui.py`), Danea
(`services/invoice_handoff.py`) e navigazione (`ui_shell.py`). È una lista da
rivedere, non un esito di merge. Il candidato Link non include la cronologia
Wine successiva alla separazione, compresi i commit `9871f40` e `1efdf04`
del webhook. Non sostituire lo staging condiviso con questo SHA.

**Prossimo gate:** autorizzare e scegliere la base di una PR Draft separata
per la sola revisione di Link. Base proposta:
`codex/production-integration-20261029`, per limitare il diff rispetto alla
base comune; niente merge né cambi alla PR Wine #12. Prima di ogni futuro
collaudo, concordare un ambiente isolato o un candidato che includa le
correzioni Wine da preservare, con CI verde sul suo SHA. Solo con nuova
autorizzazione: identificare la baseline, verificare backup e percorso di
rollback di codice **e** DB (il rollback dello script non ripristina il DB),
eseguire i punti 0–3, 5 e 6 senza vendite; `link_sales_it` e
`link_sales_foreign` restano spenti. Il punto 4 richiede una decisione separata.

## Report finale
`LINK_STAGING_ACCEPTANCE: PASS|FAIL` + elenco FAIL con passo, evidenza, file/riga se noti.
Non accendere nulla in produzione: serve l'ok del titolare (testi legali in
`docs/legal/2026-11-22-link-terms-privacy-draft.md` e tabella IVA del commercialista).
