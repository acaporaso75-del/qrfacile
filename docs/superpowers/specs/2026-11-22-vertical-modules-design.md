# QRFacile — moduli verticali: base comune e QRFacile Link (`/d`)

Data: 2026-11-22. Stato: design in approvazione. Primo modulo: **QRFacile Link**.

## Perché

QRFacile oggi vende soltanto l'etichetta digitale del vino. I moduli verticali
servono ad **aprire QRFacile a nuovi tipi di clienti** (negozi, professionisti,
ristoranti, associazioni, eventi, aziende). Il titolare vuole partire da un
modulo **semplice, utilizzabile da chiunque**: QRFacile Link. Gli altri moduli
(Menu Ristorante `/r`, Quiz/Formazione, Magazzino, Eventi/Votazioni, vCard…)
verranno costruiti e **attivati uno alla volta**, senza mai bloccare o
rallentare il sito già funzionante.

## Obiettivi

1. Una **base comune** riusabile da tutti i moduli verticali: codice QR e
   indirizzo pubblico per modulo, crediti e pagamenti, scelta del contenuto,
   statistiche, export per la stampa, attivazione per modulo.
2. **QRFacile Link** completo, per qualsiasi attività:
   - un QR fisso, indirizzo `https://www.qrfacile.it/d/<codice>`;
   - il cliente **sceglie il tipo di contenuto** e può **cambiarlo quando vuole**
     senza ristampare: **Link** (qualsiasi URL), **PDF** (listino, menu,
     catalogo, istruzioni), **Mini-pagina** (logo, titolo, testo breve e
     pulsanti: Chiama, WhatsApp, Email, Mappa, Sito, Instagram/Facebook);
   - i tipi sono **estendibili "a cassetti"**: aggiungerne uno (es. vCard,
     WhatsApp diretto, Recensione Google) non richiede di toccare gli altri;
   - il cliente **sceglie le statistiche per ogni QR** e può cambiarle:
     nessuna / solo conteggi / dettagliate (vedi sotto);
   - prezzo: **1 credito "QR Link" per QR**, qualunque tipo; restano i 3 QR
     gratuiti e il pacchetto esistente "QR Link 10" (€29);
   - export per la stampa (PNG, SVG, PDF) come per il vino.
3. **Registrazione "Azienda o professionista"** per chi non è cantina né
   studio; cantine e studi già registrati usano Link dal loro account.

## Non obiettivi (per questo progetto)

- Costruire Menu Ristorante, Quiz, Magazzino, Eventi o vCard come moduli
  separati: arriveranno dopo, sulla stessa base.
- Editor grafico libero o costruttore di siti: la Mini-pagina ha un formato
  fisso.
- Statistiche con geolocalizzazione da IP o profilazione.
- Modificare il modulo Wine (`/e`), i suoi prezzi o i suoi flussi.

## Anti-obiettivi (sarebbe un fallimento anche se "funziona")

- Rompere o rallentare un QR già stampato (vino `/e`, vecchio sito WordPress,
  QR Link beta).
- Mostrare un modulo incompleto ai clienti prima che sia attivato.
- Introdurre cookie, banner cookie o raccolta di dati personali dei visitatori.
- Duplicare crediti, pagamenti, export o statistiche per ogni modulo.

## Vincoli

- Applicazione esistente: FastAPI + PostgreSQL, HTML generato lato server
  (`ui_shell.page`), CSRF su ogni POST autenticato, accessibilità WCAG 2.1 AA,
  test pytest con PostgreSQL in CI, migrazioni SQL transazionali in `sql/`.
- Il rilascio di produzione in corso (PR #12) non deve dipendere da questo
  progetto: il lavoro va su un branch separato e arriva in produzione spento.
- I QR Link beta esistono già in `qr_items` (`qr_type='external'`,
  `payload.url`); quelli stampati come `/e/<slug>` vengono inoltrati a `/d/`
  (già nel rilascio, commit `a3f97a3`). Devono continuare a funzionare dopo
  la migrazione al nuovo modulo.
- Lettere riservate agli indirizzi dei moduli (`d`, `r`, …) non possono
  coincidere con le pagine del vecchio sito (verificato da
  `scripts/check_historic_qr.py` e dall'elenco in `legacy_routes`).
- Privacy: nessun indirizzo IP, user-agent completo, cookie o identificativo
  del visitatore salvato, in nessuna modalità di statistica.
- Le pagine pubbliche dei moduli non usano cookie né script di terze parti.

## Approcci considerati

| Approccio | Sintesi | Esito |
|---|---|---|
| **1. Base comune + moduli** | Una base condivisa (QR, crediti, statistiche, export, attivazione) e ogni modulo che aggiunge solo prefisso, tipi di contenuto e pagine | **Scelto** dal titolare: il primo modulo costa un po' di più, ogni modulo successivo molto meno; tutti si comportano allo stesso modo per il cliente; il vino resta intatto |
| 2. Ogni modulo per conto suo | Copia e adattamento del codice del vino per ogni modulo | Scartato: sei copie di crediti, statistiche ed export da mantenere |
| 3. Applicazione separata per i moduli | Secondo sito accanto al vino | Scartato: doppi account, pagamenti e server, troppo per l'azienda oggi |

## Decisioni del titolare

- Primo modulo: **QRFacile Link**, semplice, per tutti.
- Il cliente **sceglie il tipo di contenuto** (Link, PDF, Mini-pagina; altri in
  seguito) e può cambiarlo.
- Il cliente **sceglie il livello di statistiche** per ogni QR.
- **Prefisso per modulo**: `/e` resta al vino, `/d` per Link, `/r` per Menu
  Ristorante, e così via.
- I moduli si **attivano uno alla volta**, senza bloccare il sito funzionante;
  si può far lavorare anche Codex (collaudi su staging).
- **Vendita online a tutti**: aziende e professionisti con Partita IVA,
  privati e associazioni con codice fiscale, clienti UE ed extra-UE.
- **Prezzo "QR Link 10": €29 IVA inclusa** (imponibile €23,77 con IVA 22%).

## Design

### Base comune (riusata da tutti i moduli)

- **Registro dei moduli** (`qrfacile_app/modules/registry.py`): per ogni modulo
  chiave, nome, prefisso (`d`, `r`…), tipi di contenuto ammessi, tipo di
  credito, stato di attivazione. Un modulo **spento** non compare nel menu né
  nel listino, le sue pagine di gestione rispondono 404 e il suo indirizzo
  pubblico serve solo i QR già esistenti (mai rompere un QR stampato).
- **Attivazione** (scelta del costruttore, rivista dopo il controllo del
  revisore): interruttori salvati nel database e gestiti dall'area Admin
  (`/admin/modules`), con registro di chi li ha cambiati e quando; nessun
  riavvio né deploy per accendere o spegnere un modulo o le sue vendite.
  In staging si attivano per i collaudi, in produzione quando decide il titolare.
- **Il beta QR Link attuale** (pagine `/app/new-external`, `/app/external/<id>`,
  pacchetto `generic_10`) resta **esattamente com'è** finché Link è spento;
  quando si accende, le vecchie pagine reindirizzano a `/app/link/...` e i QR
  migrati compaiono nella nuova dashboard.
- **Proprietà**: ogni QR Link appartiene all'account che lo crea
  (`owner_user_id`), come oggi; i 3 gratuiti valgono per account; uno studio
  crea QR Link per sé, non per conto delle cantine clienti (estensione futura).
- **QR dei moduli**: si riusa `qr_items` (slug univoco già garantito,
  proprietario, stato). Nuova colonna `module` (es. `link`) e il contenuto
  nella colonna `payload` (JSON versionato per tipo). I QR beta
  `qr_type='external'` vengono migrati a `module='link'`, tipo `link`, con lo
  stesso slug.
- **Tipi di contenuto "a cassetti"** (`qrfacile_app/modules/content_types/`):
  ogni tipo dichiara validazione del modulo, form di modifica, comportamento
  pubblico (redirect o pagina) e campi. Primi tre: `link`, `pdf`, `minipage`.
- **Risolutore pubblico per prefisso**: `/d/<slug>` (e in futuro `/r/<slug>`…)
  legge il QR, controlla stato e modulo, applica il tipo di contenuto
  (redirect 302 no-store per `link`; servizio del file per `pdf`; pagina HTML
  per `minipage`). Pagina neutra "QR non attivo" se manca o è in bozza.
- **Statistiche** (tabella `qr_scan_daily`: qr_item_id, giorno, ora, categoria
  dispositivo, lingua, contatore): scritte con un `UPDATE … +1` per riga
  aggregata. Livelli scelti dal cliente per QR:
  - *nessuna*: nessuna scrittura;
  - *solo conteggi*: giorno + contatore;
  - *dettagliate*: giorno, ora, categoria dispositivo (telefono/tablet/
    computer, iOS/Android/altro) ricavata dallo user-agent e subito scartata,
    lingua principale da `Accept-Language`.
  Mai salvati IP, user-agent completo, cookie o identificativi. Paragrafo
  dedicato nell'informativa privacy (statistiche aggregate per conto del
  cliente).
- **Crediti e pagamenti**: tipo di credito `generic` già esistente; 3 QR
  gratuiti per account, poi 1 credito per QR; nessun credito per cambiare tipo
  o contenuto. Acquisto con il checkout PayPal esistente e passaggio a Danea
  con snapshot fiscale congelato nell'ordine, come per Wine.
- **Profilo di fatturazione per utente** (nuova tabella `billing_profiles`,
  usata da `business` e `studio`; le cantine continuano a usare `wineries`):
  tipo cliente (azienda/professionista con P.IVA, privato, associazione/ente),
  paese, denominazione o nome e cognome, P.IVA e/o codice fiscale, indirizzo,
  SDI o PEC per l'Italia, email per le fatture. Richiesto al primo acquisto.
- **Trattamento IVA del pacchetto €29 IVA inclusa** (decisione del titolare;
  la tabella va **confermata dal commercialista prima dell'attivazione estero**):

  | Cliente | IVA | Totale | Fattura Easyfatt-Xml |
  |---|---|---|---|
  | Italia (P.IVA, codice fiscale, enti) | 22% inclusa | €29,00 | SDI/PEC o codice destinatario `0000000` per privati, codice fiscale |
  | UE privato | 22% italiana sotto la soglia OSS di €10.000/anno; oltre, aliquota del paese (configurabile) | €29,00 | privato estero, codice destinatario `XXXXXXX` |
  | UE azienda con P.IVA valida (verifica VIES) | non imponibile, inversione contabile | €23,77 | dicitura di inversione contabile, `XXXXXXX` |
  | Extra-UE | fuori campo IVA | €23,77 | fuori campo, `XXXXXXX` |

  Il calcolo è in una sola funzione con test per ogni riga; codici IVA e
  diciture Easyfatt per i casi esteri vengono da una tabella di configurazione
  da validare con il commercialista. Lo snapshot dell'ordine conserva categoria,
  aliquota, base e motivo dell'esenzione.
- **Due interruttori di vendita**: `link_sales_it` (Italia, attivabile con il
  modulo) e `link_sales_foreign` (UE ed extra-UE, attivabile solo dopo l'ok del
  commercialista). Quando l'estero è spento, chi non è in Italia vede
  "Richiedi un preventivo".
- **Export**: riuso delle funzioni di `export_qr_ui` (PNG, SVG, PDF A4) con
  l'indirizzo `/d/<slug>`.

### QRFacile Link: esperienza del cliente

- **Registrazione "Azienda o professionista"**: email, password, conferma,
  nome attività, Termini e Privacy; dati di fatturazione facoltativi (richiesti
  al primo acquisto, come per la Cantina); verifica email obbligatoria. Nuovo
  ruolo `business` (vincolo `users_role_check` esteso).
- **Dashboard Link** (`/app/link`): elenco dei QR con nome, tipo, stato e
  inquadrature degli ultimi 30 giorni (se le statistiche sono attive);
  pulsante "Crea un QR". Primo accesso: guida in 3 passi (scegli il tipo,
  inserisci il contenuto, scarica il QR).
- **Creazione/modifica** (`/app/link/<id>`): nome interno, tipo di contenuto
  (scheda per tipo), livello di statistiche, anteprima del QR, download
  PDF/PNG/SVG, "Prova il QR", Pubblica/Metti in bozza. Cambiare tipo conserva
  il contenuto degli altri tipi finché il cliente non salva.
- **Tipi iniziali**:
  - *Link*: URL http(s), max 2000 caratteri.
  - *PDF*: file PDF fino a 10 MB, controllo della firma `%PDF` e dimensione,
    servito con `Content-Type: application/pdf`, `Content-Disposition: inline`,
    nome file sicuro; sostituire il PDF non cambia il QR.
  - *Mini-pagina*: logo (immagine come per i loghi cantina), titolo, testo
    breve (max ~600 caratteri), fino a 6 pulsanti scelti da un elenco
    (Chiama, WhatsApp, Email, Mappa, Sito, Instagram, Facebook); colori della
    palette QRFacile; nessun cookie, nessuno script esterno.
- **Accesso**: anche ruoli `winery` e `studio` possono usare Link dal proprio
  menu (stesso credito `generic`).

### Migrazioni e compatibilità

- `sql/2026_vertical_modules_base.sql`: colonna `qr_items.module`, tabella
  `qr_scan_daily`, indici, ruolo `business` nel vincolo utenti, conversione dei
  QR `external` esistenti in `module='link'`, tipo `link`. Transazionale,
  idempotente, con verifica dei conteggi.
- `/e/<slug>` continua a inoltrare a `/d/<slug>` i QR Link.
- `scripts/check_historic_qr.py` esteso ai QR dei moduli (`/d`).

### Testi legali

- Bozza preparata dal costruttore e approvata dal titolare prima
  dell'attivazione: clausola nei Termini sui contenuti caricati dai clienti
  (PDF, mini-pagine, link: responsabilità del cliente, divieto di contenuti
  illeciti o ingannevoli, rimozione su segnalazione) e paragrafo nella Privacy
  sulle statistiche aggregate trattate per conto del cliente.
- Nuove versioni dei documenti legali nel sistema versionato esistente;
  pubblicazione al momento dell'attivazione di Link; i nuovi account le
  accettano alla registrazione, gli account esistenti al primo uso di Link.
- Segnalazione abusi: link "Segnala contenuto" sulle mini-pagine e sulla
  pagina "QR non attivo", con coda nell'area Admin.

### Rilascio "spento" e attivazione

1. Sviluppo su branch dedicato, test e CI come per il resto.
2. Merge e deploy con `QRFACILE_MODULES_ENABLED` vuota: nessun cambiamento
   visibile; i QR Link esistenti continuano a funzionare.
3. Attivazione su staging, collaudo (Codex: UX, accessibilità, sicurezza
   upload, statistiche, pagamenti Sandbox).
4. Attivazione in produzione quando il titolare decide.

## Lasciato al costruttore

- Struttura interna dei file del registro e dei tipi di contenuto, purché
  aggiungere un tipo non richieda modifiche agli altri.
- Dettagli grafici entro lo stile esistente (`static/app.css`, componenti
  già usati per Wine).
- Granularità esatta delle categorie dispositivo e normalizzazione della
  lingua.
- Ordine interno dei lavori e suddivisione in commit.

## Consegna della fase locale — 2026-12-09

I cinque flussi sono stati provati separatamente, con dati fittizi. Gli SHA
qui sotto identificano il codice verificato, non un rilascio combinato.
Nessun ramo è stato unito alla PR Wine e nessun nuovo modulo è stato attivato.

| Modulo | SHA applicativo locale | Ultimo risultato utile |
|---|---|---|
| Link | `fd7c7c8`, `claude/qrfacile-link-module` | Stesso QR dopo cambio destinazione o sostituzione del contenuto. Galleria incompleta rifiutata, destinazione funzionante conservata. Il controllo dei QR storici verifica il redirect senza seguirlo. |
| Menù | `5a4c58b`, `codex/qrfacile-menu` | Dall'editor si pubblica, scarica il PDF e aggiorna la carta. Stesso PNG; una correzione non valida lascia visibile la carta precedente. |
| Quiz/Formazione | `769180b`, `codex/qrfacile-quiz` | Il quiz pubblicato resta ritrovabile e scaricabile ma non modificabile. L'ospite risponde senza account e senza salvare tentativi. |
| Eventi | `e79479d`, `codex/qrfacile-eventi` | Lo stesso QR mostra la nuova sala dopo una modifica valida. Il programma è leggibile senza account. |
| Magazzino | `39f8820`, `codex/qrfacile-magazzino` | Stesso QR dopo il cambio scaffale. Dopo il login il proprietario torna alla scheda; un altro account riceve 404. |

Le prove comprendono verifiche HTTP e isolamento su PostgreSQL 16.16
locale, oltre ai controlli a 320 px sui passaggi indicati nei singoli rami.
Per Link, vedere [la checklist esistente](../../LINK_MODULE_STAGING_ACCEPTANCE.md),
inclusa la catena del QR beta `/e/` → `/d/` prima e dopo la migrazione. Per
gli altri moduli, vedere le appendici omonime di questa specifica sullo
SHA in tabella. Pubblicazione ed export dei prototipi sono nel router di
collaudo, non nell'app distribuita. Staging, telefono fisico, stampa e
configurazioni reali restano da verificare; vendita, legale e IVA sono gate
separati.

**Home:** la PR Wine #12 è ancora Draft su `c3c36f1`, Compliance CI verde
(run `47551494074` su quello SHA, non sui rami locali). Il controllo
registrato in `64fdca2` ha confermato le sei schede in testa a 320–3840 px;
bottiglia e guida sono nel modulo Wine. In GS1/stampa `4d48948`, con la
preview simulata, la vetrina retroetichetta precede ancora le schede:
collocazione da decidere sul ramo separato, non corretta qui. Il tutorial
Wine non viene pubblicato prima del GO. La correzione del ritorno dal login
è nel ramo Magazzino; il difetto corrispondente letto nella PR #12 non è
stato corretto in Wine.

**Ripresa (2026-12-12):** ramo Link pubblicato separatamente, CI verde sul
candidato `888fc99`. Per SHA, CI e confronto con Wine, vedere
[candidato Link e prossimo gate](../../LINK_MODULE_STAGING_ACCEPTANCE.md#candidato-link-e-prossimo-gate).
Il prossimo passo richiede la scelta autorizzata della base di una Draft PR
dedicata. Il candidato Link non va installato al posto di Wine sullo staging
condiviso: un futuro collaudo richiede un ambiente isolato o un candidato
compatibile, e autorizzazioni distinte per deploy, vendite e attivazione.


## Seguito locale — 2026-12-09

Il flusso base Link è verificato in locale nel ramo separato, con il
collaudo staging ancora da autorizzare. Non è un'attivazione. Il prossimo
modulo è **Menù**, perché riusa una pagina da leggere senza login e il QR
stabile, senza richiedere nuove transazioni. Ordine proposto: Menù →
Quiz/Formazione (risposte e tentativi) → Eventi (agenda e, in seguito, possibili
votazioni riusando Quiz) → Magazzino (accessi di reparto e movimenti
transazionali). Si lavora a un solo modulo per volta.

### Menù: compilazione e anteprima locale

Ramo locale `codex/qrfacile-menu` dalla base Link verificata `3feb3cb`.
Un ristoratore prova a scrivere il titolo della carta, organizzare i piatti
in sezioni e controllare da telefono una resa leggibile prima di pubblicare.
Il primo incremento copre l'editor con campi etichettati e un'anteprima
che mantiene l'ordine di due sezioni, fino a tre piatti ciascuna, con nome
e descrizione facoltativa. Questi limiti sono del prototipo, non del listino.
L'editor segnala se una sezione compilata non ha un nome o un piatto, o se
una descrizione è priva di nome del piatto.

Verifica: inviare un menù fittizio dall'editor al renderer in locale e
controllare a 320 px il titolo, l'ordine, i testi lunghi, la tastiera e i
messaggi di errore. Si riusano l'HTML server-side e il guscio delle anteprime
Link, senza scritture e senza una nuova applicazione. Il tipo non è inserito
tra quelli di Link e non ha ancora URL pubblico, salvataggio, upload, prezzi,
allergeni, crediti o attivazione. `/menu` resta «In arrivo».

**Verificato in locale nel commit che registra questa prova:** 11 test
mirati (inclusa la compatibilità della Galleria Link) e un giro Chrome
headless a 320 px su un banco di prova HTTP circoscritto al loopback.
Editor → due sezioni nell'ordine → anteprima senza overflow, focus visibile,
zero violazioni axe 4.10.2. Sezione senza nome: HTTP 422 nel banco di prova,
con messaggio specifico. Il tipo non è montato nell'applicazione; nessuna
prova di account, persistenza, QR pubblico, staging o telefono reale.

### Menù: salva e ritrova una bozza privata

Base locale `88fca66`. Il ristoratore autenticato inserisce un menù, lo
salva, lo ritrova nelle proprie bozze e lo riapre per cambiare un piatto e
controllare l'anteprima. Se sbaglia un campo, il modulo conserva quanto
ha scritto. Un altro account non può né leggere né modificare la bozza.
Verificare il giro con due attori fittizi, incluso un rifiuto lato server,
controlli CSRF e slug invariato dopo una modifica.

Si usa solo `qr_items`, con `module='menu'`, `qr_type='menu'` e stato
`bozza`. Non si usa `external`, per non far comparire il menù tra i QR Link
beta. Il valore del tipo va verificato sullo schema reale prima di un
collaudo autorizzato; non si aggiungono tabelle né migrazioni qui. Tutte le
route di gestione rispondono 404 quando lo switch `menu` è assente o spento,
anche all'admin. Nessuno switch viene acceso. Fuori ambito: pubblicazione,
export, crediti, prezzi, allergeni, nuovi account e modifiche alla home.

**Verificato in locale nel commit che registra questa prova:** 32 test mirati
e un giro Chrome a 320 px sulle route effettive in loopback, con due account
fittizi e query simulate. Errore 422 con dati riproposti; due salvataggi, stessa
bozza e stesso slug; altro account e modulo spento 404; CSRF mancante 403;
nessun `/r/` pubblico. Il test di integrazione PostgreSQL è pronto ma non
eseguito in questo ambiente. Audit statico: 0 finding. Nessuna prova su
staging o con account reali.

### Menù: lettura locale di un QR di prova

Base locale `9b43163`. Un ospite che inquadra un QR prova `/r/<slug>`
su un banco di prova locale e legge la carta, senza account, cookie o
statistiche. Il renderer riusa la stessa carta dell'anteprima. La lettura
accetta solo righe `attiva` con `module` e `qr_type` entrambi `menu`; bozze
e QR di altri tipi restano 404. La compatibilità con le vecchie righe
`external` senza modulo si applica solo a Link su `/d/`, che non deve
cambiare destinazione per alcun QR conosciuto.

Verificare il giro a 320 px con un menù, una bozza e un QR Link beta
fittizi, e le due interrogazioni con scope distinto. Il lettore Menù
resta non montato nell'applicazione: prima di registrare `/r/<slug>` va
verificato lo schema PostgreSQL e collaudato il passaggio da bozza a
pubblicato. Nessuna attivazione, export, modifica a Wine, PR o deploy.

**Verificato in locale nel commit che registra questa prova:** 78 test mirati
e una prova Chrome a 320 px su loopback con DB simulato. Menù 200 senza
overflow, cookie o violazioni axe; bozza e prefissi incrociati 404; Link beta
302 verso lo stesso indirizzo. Cinque interrogazioni di sola lettura, nessuna
statistica registrata per Menù. Il test PostgreSQL è preparato ma non è stato
eseguito. La route `/r/` del banco di prova non è presente nell'app.

### Menù: pubblicazione di prova sullo stesso QR

Base locale `226928d`. Il ristoratore prova la pubblicazione dopo aver
controllato la propria bozza nell'anteprima privata. Solo una bozza completa,
dello stesso account e modulo, può passare ad `attiva`. Il passaggio conserva
ID, contenuto, slug e indirizzo; due invii non pubblicano due volte. Un ospite
legge dallo stesso `/r/<slug>` solo dopo il passaggio. CSRF, account non
proprietario, menù incompleto e stato sospeso devono impedire la scrittura.

La prova collega il comando e il lettore solo in un banco di prova locale,
con dati fittizi. Il comando non viene montato né aggiunto all'area privata
dell'app reale. Restano fuori ambito modifica dei menù pubblicati, export,
crediti, fatturazione, prezzi, migrazioni e switch. Prima di registrare le
route restano la verifica PostgreSQL e l'autorizzazione al collaudo.

**Verificato in locale nel commit che registra questa prova:** 20 test
mirati e un giro Chrome a 320 px su loopback con DB simulato. Salvataggio →
anteprima → 404 per l'ospite → pubblicazione → lettura 200 sullo stesso
indirizzo. Contenuto e slug invariati, una sola scrittura di pubblicazione
anche dopo la ripetizione, CSRF assente 403 e altro account 404. Il lock e
i vincoli SQL sono verificati nei test simulati; concorrenza PostgreSQL reale
non ancora verificata. Il comando e `/r/` non sono montati nell'app.

### Menù: QR scaricabile nel collaudo locale

Base locale `2caf77b`. Il ristoratore scarica il codice di un menù già
pubblicato, in PNG, SVG o PDF A4 con gli stessi generatori di Link. Il PNG
decodificato deve aprire lo stesso `/r/<slug>` anche dopo un altro download.
Una bozza, un record di un altro account o un indirizzo pubblico assente
non devono produrre un file da stampare. Il codice usa l'origine configurata,
non quella fornita dalla richiesta del browser.

Verificare i tre formati e decodificare il PNG in un banco di prova locale,
poi aprire il menù da telefono emulato. Il comando resta non montato
nell'app reale. Nessuna stampa fisica, attivazione, migrazione, integrazione
con GS1, modifica a Wine o operazione su altri ambienti.

**Verificato in locale nel commit che registra questa prova:** 33 test
mirati e una prova Chrome a 320 px su loopback con DB simulato. PNG,
SVG e PDF A4 restituiti; il PNG decodifica l'indirizzo configurato e apre
la carta, con byte identici al secondo download. Bozza e altro account 404.
A switch spento il download è negato ma il codice già stampato continua
a leggere il menù nel banco di prova. Il PNG di Link mantiene URL e nome.
Nessuna prova di stampa fisica o integrazione PostgreSQL reale in questo giro.

### Menù: aggiorna la carta senza ristampare

Base locale `6bb68d3`. Il ristoratore ritrova la propria carta pubblicata
accanto alle bozze, ne modifica un piatto e salva. Il cliente con il QR
stampato continua ad aprire lo stesso indirizzo, ma vede il nuovo piatto.
Un errore di compilazione non sovrascrive la carta pubblicata; un altro
account e una carta sospesa non possono essere modificati. Si usa lo
stesso editor, con stato e messaggio di salvataggio espliciti.

Verificare il giro a 320 px su loopback con dati fittizi, incluso un
tentativo non valido e il confronto tra i PNG prima e dopo l'aggiornamento.
Il tipo QR, owner, stato, slug e percorso non cambiano. Modifica da
pubblicato è abilitata solo per Menù nella base condivisa; il comando di
pubblicazione, il lettore e l'export continuano a non essere montati
nell'app. Fuori ambito: prezzi, terminali di stampa, migrazioni,
abilitazioni e collaudo su altri ambienti.

**Verificato in locale nel commit che registra questa prova:** 35 test
mirati e una prova Chrome a 320 px su loopback con DB simulato. Dopo un
errore 422 la carta mostra ancora il vecchio piatto; un solo aggiornamento
valido rende visibile il nuovo. Altro account e stato sospeso 404.
Il PNG decodifica lo stesso indirizzo, resta identico byte per byte e la
carta rimane pubblicata. Nessuna stampa fisica o prova su PostgreSQL reale.

Il flusso base Menù, dalla compilazione alla modifica dopo la pubblicazione,
è ora coperto nel prototipo locale. Restano schema PostgreSQL, collegamento
delle route di pubblicazione/lettura/export, verifica su telefono e collaudo
staging solo con autorizzazione. Menù resta «In arrivo». Si può proseguire
con la definizione locale di Quiz/Formazione, su ramo separato e senza
anticipare nessuna di queste autorizzazioni.

### Quiz/Formazione: componi e prova una verifica

Ramo locale `codex/qrfacile-quiz` dalla base Menù `b28f82d`. Un formatore
compila il titolo e da una a tre domande, ognuna con tre risposte diverse
e una sola corretta. Apre l'anteprima privata, risponde come farebbe un
partecipante e ottiene il risultato con il riepilogo delle risposte corrette.
La correzione avviene sul contenuto del quiz, non sui valori di punteggio
inviati dal browser. Le soluzioni non compaiono nel modulo da compilare.

Verificare l'editor, una domanda incompleta, una prova corretta e una errata,
l'ordine, le etichette dei campi e la lettura del risultato al browser a
320 px. Nessun tentativo, account di partecipante, nominativo, cronologia,
statistica o certificato viene salvato. Fuori ambito: corsi a più lezioni,
pubblicazione, QR, graduatorie, votazioni Eventi e modifiche ai moduli
esistenti. In questo primo incremento il tipo non era ancora montato
nell'app; `/quiz` resta «In arrivo».

**Verificato in locale nel commit che registra questa prova:** 21 test
mirati, inclusa la regressione sui campi Menù, e una prova Chrome a 320 px
su loopback. Una domanda incompleta è rifiutata con 422; due domande
compilate da browser danno risultati 1/2 e 2/2 con la tastiera. Nessuna
soluzione nei campi prima dell'invio, nessun tentativo o cookie salvato,
nessuno scorrimento orizzontale e zero violazioni axe 4.10.2 nel modulo di
risposta. Il banco di prova non è una route dell'app.

### Quiz/Formazione: salva e prova la propria bozza

Base locale `d6a0b5a`. Il formatore salva un quiz, lo ritrova nel proprio
elenco, corregge una domanda e prova il punteggio da telefono. La prova
usa il contenuto della bozza salvata e non registra le risposte; l'altro
account non può aprire, riscrivere o correggere la bozza. Salvataggio e
correzione di prova richiedono CSRF. Un errore in compilazione conserva i
campi già inseriti.

Si riusano l'editor privato Menù e `qr_items`, con `module='quiz'`,
`qr_type='quiz'`, stato `bozza` e slug invariato quando si modifica.
`/q` è soltanto un prefisso candidato, non è registrato. Lo switch
`quiz` resta assente/spento e l'area risponde 404, anche per l'admin.
Restano fuori ambito versioni pubblicate, tentativi persistenti,
pagamenti, cambi di schema reale, pubblicazione ed export.

**Verificato in locale:** `pytest -q -m 'not integration'`: 784 passati,
5 saltati, 36 esclusi. Prova Chrome su loopback a 320 px con archivio
simulato e due account fittizi: errore 422 con campi conservati, riapertura
e modifica della bozza, risultati 1/1 e 0/1 senza scritture, 403 senza
CSRF, 404 per l'altro account, per lo switch spento e per `/q`. Nessuno
scorrimento orizzontale nell'anteprima o nel risultato e zero violazioni
axe-core 4.10.2 WCAG 2.1 A/AA nella prova. Compilazione, audit (zero
segnalazioni) e verifica transazioni SQL superati. Il test di integrazione
su PostgreSQL non è stato eseguito; nessuna verifica su staging.

### Quiz/Formazione: pubblicazione di prova e risposta senza account

Base locale `7f18e3e`. Dopo aver provato la bozza, il formatore la pubblica
nel banco di prova. Il partecipante apre da telefono lo stesso indirizzo
`/q/<slug>`, sceglie le risposte e vede il risultato senza login. Prima
della pubblicazione, l'indirizzo restituisce 404. Si riusano il passaggio
di stato di Menù, la lettura per tipo e il renderer del Quiz: solo il
proprietario con CSRF può pubblicare un contenuto completo; un secondo
invio non modifica la riga. Il risultato non crea tentativi, cookie né
statistiche e l'indirizzo non cambia.

Verificare su loopback con dati fittizi: bozza → 404 → pubblicazione →
lettura e risposta a 320 px; confermare stato, contenuto e slug invariati
al secondo invio, punteggio lato server e zero scritture del partecipante.
Provare anche altro account, CSRF mancante, invio incompleto e prefisso
incrociato con Link/Menù. La pubblicazione e le route ospite restano
non montate nell'app reale. Fuori ambito: download, editing da pubblicato,
attivazione, crediti, tracciamento, registro allievi e migrazioni reali.

**Verificato in locale nel commit di questo incremento:** 86 test
mirati, 3 di integrazione esclusi; una prova Chrome headless a 320 px su
loopback con archivio simulato. Il partecipante passa da 404 a 200 sullo
stesso indirizzo e ottiene 1/1 da tastiera; risposta incompleta 422, altro
account 404 e CSRF mancante 403. Una scrittura per pubblicare, zero per
rispondere, nessun cookie o overflow, zero violazioni axe-core 4.10.2 WCAG
2.1 A/AA nella pagina e nel risultato. Menù e Link rifiutano il prefisso
incrociato; il vecchio QR Link conserva il 302. Compilazione, audit e
controllo transazioni SQL superati. Non è stato eseguito PostgreSQL reale.
Quiz resta «In arrivo»; prossimo incremento locale: export del QR
pubblicato usando i formati comuni.

### Quiz/Formazione: scarica il QR pubblicato

Base locale `240d6b4`. Il formatore scarica PNG, SVG o PDF A4 di un quiz
già pubblicato nel banco di prova. Il codice inquadrato dal partecipante
apre il quiz senza login, allo stesso indirizzo del primo download. Si
riusano il controllo proprietario di Menù, la lettura di `qr_items` e i
generatori di Link: niente export per bozze, righe sospese, altro account
o switch spento. L'URL viene dall'origine configurata e non dall'host
inviato dal browser.

Verificare i tre formati e decodificare il PNG in Chrome a 320 px su
loopback, quindi rispondere da ospite. Controllare che il PNG ripetuto
sia identico e che il codice già scaricato si apra ancora se la gestione
è spenta. I download non scrivono nel DB. L'handler resta non montato
nell'app reale. Fuori ambito: stampa fisica, migrazioni, attivazione,
editing da pubblicato, crediti e collaudi su altri ambienti.

**Verificato in locale nel commit di questo incremento:** 84 test mirati
e una prova Chrome a 320 px su loopback con dati simulati. PNG, SVG e
PDF A4 scaricabili; il PNG ripetuto è identico byte per byte e decodifica
`/q/<slug>` sull'origine configurata. Bozza, sospeso, altro account e
gestione disattivata: 404 per l'export. Con gestione spenta lo stesso
PNG apre il quiz e l'ospite ottiene 1/1 da tastiera, senza cookie o
scritture. Riuso verificato con i test Menù e Link beta; compilazione e
audit superati. Nessuna prova su PostgreSQL reale, stampa o staging.

Il prototipo Quiz copre il flusso locale da bozza a risposta dal QR
scaricato. Restano verifica dello schema PostgreSQL, montaggio delle
route, prova su telefono e collaudo staging autorizzato. Quiz resta
«In arrivo». In assenza di tali prerequisiti, il prossimo lavoro locale
indipendente è Eventi, partendo da un programma leggibile senza login.

### Eventi: componi e controlla il programma

Ramo locale `codex/qrfacile-eventi` dalla base Quiz `423dee3`.
Un'associazione o un organizzatore scrive il nome, il luogo e l'orario
dell'evento, poi aggiunge da uno a tre appuntamenti con titolo, data e
ora e, se serve, una sala. L'anteprima mostra il programma in ordine
cronologico anche se gli appuntamenti sono inseriti al contrario. Un
appuntamento incompleto o fuori dalle date dell'evento è segnalato;
quanto già scritto rimane nel modulo. Gli orari sono quelli locali
dell'evento, senza conversioni.

Si riusano campi, validazione data/ora e intestazione del tipo «Evento»
di Link, senza cambiare la sua scheda o il suo file calendario. Verificare
in Chrome a 320 px compilazione, errore e anteprima da tastiera, orari
leggibili, testi lunghi e assenza di cookie o script esterni. Usare solo
un banco di prova locale, senza DB e senza registrare il tipo tra quelli
di Link. Fuori ambito: salvataggio, pubblicazione, QR, biglietti,
iscrizioni, votazioni, crediti e nuove route dell'app.

**Verificato in locale nel commit di questo incremento:** 41 test mirati,
2 di integrazione esclusi; regressione scheda e calendario Link inclusa.
Nel banco di prova Chrome a 320 px il campo è raggiungibile da tastiera,
un appuntamento fuori orario dà 422 senza perdere i dati, e l'anteprima
200 riordina 09:00 prima di 17:00. Nessuno scorrimento orizzontale, cookie
o richieste esterne; zero violazioni axe-core 4.10.2 WCAG 2.1 A/AA
nell'anteprima. Compilazione e audit superati. Senza DB o staging,
Eventi resta «In arrivo». Prossimo incremento: salvataggio e riapertura
della propria bozza tramite l'editor privato condiviso.

### Eventi: salva e riapri la bozza del programma

Base locale `e3298ab`. L'organizzatore autenticato salva il programma,
lo ritrova nel proprio elenco, corregge sala e orario e controlla
l'anteprima da telefono. Solo il proprietario può aprire o modificare la
bozza; salvataggio e modifica richiedono CSRF. Una correzione non valida
mantiene i campi inseriti ma non sovrascrive i dati salvati.

Si riusano l'editor privato e `qr_items` con `module='events'`,
`qr_type='events'` e stato `bozza`. `/a/<slug>` è un indirizzo candidato,
non montato; lo slug non cambia dopo la correzione. L'area privata
`/app/events` risponde 404 se lo switch manca o è spento, anche per
l'admin. Verificare su loopback con archivio e due account fittizi:
salvataggio, riapertura, anteprima ordinata, errore con dati conservati,
CSRF mancante e accesso di un altro account. Fuori ambito: pubblicazione,
export, migrazioni reali, iscrizioni, crediti e accensione dello switch.

**Verificato in locale nel commit di questo incremento:** 67 test mirati,
3 di integrazione esclusi; una prova Chrome a 320 px su loopback con
archivio simulato. Creazione e modifica sullo stesso slug; una modifica
fuori orario dà 422 con dati riproposti e non sovrascrive la bozza.
L'anteprima mostra 09:00 prima di 16:30 e la sala aggiornata, senza
overflow e con zero violazioni axe-core 4.10.2 WCAG 2.1 A/AA. CSRF
mancante 403; altro account, switch spento e URL pubblico 404.
Compilazione e audit superati. PostgreSQL reale, telefono fisico e
staging non verificati. Prossimo incremento: pubblicazione di prova e
lettura ospite sullo stesso indirizzo, solo su loopback.

### Eventi: pubblica di prova e apri il programma senza login

Base locale `a7ec19f`. Dopo aver controllato l'anteprima, l'organizzatore
pubblica la propria bozza completa nel banco di prova. Il partecipante
apre lo stesso `/a/<slug>` e vede gli appuntamenti in ordine, con data,
ora e sala, senza login. Prima della pubblicazione l'indirizzo restituisce
404; ripetere l'invio non cambia lo slug o il contenuto. Spegnere la
gestione impedisce nuove pubblicazioni, senza spezzare un indirizzo già
pubblicato.

Si riusano il passaggio di stato con lock e CSRF, la lettura per tipo e
lo stesso renderer dell'anteprima. Verificare su loopback a 320 px con
dati fittizi: 404 → 200, un solo aggiornamento di stato, zero scritture
dell'ospite, altro account 404 e CSRF mancante 403; verificare anche
prefissi incrociati e continuità del QR Link beta. Il comando e il
lettore pubblico non sono montati nell'app. Fuori ambito: export,
editing da pubblicato, calendario Link, votazioni, crediti e staging.

**Verificato in locale nel commit di questo incremento:** 97 test mirati,
5 di integrazione esclusi; una prova Chrome a 320 px su loopback con
archivio simulato. Il programma passa da 404 a 200 allo stesso indirizzo.
Un solo aggiornamento, anche ripetendo il comando; slug e contenuto
invariati. Altro account 404 e CSRF mancante 403; prefissi incrociati
rifiutati e Link beta ancora 302 alla stessa destinazione. L'ospite
legge il programma ordinato a gestione spenta, senza login, cookie,
scritture o overflow; zero violazioni axe-core 4.10.2 WCAG 2.1 A/AA.
Compilazione, audit e controllo transazioni SQL superati. Non eseguito
su PostgreSQL reale, telefono fisico o staging. Eventi resta «In arrivo».
Prossimo incremento: QR scaricabile nei formati comuni.

### Eventi: scarica il QR del programma pubblicato

Base locale `7c57014`. L'organizzatore scarica PNG, SVG o PDF A4 del
programma pubblicato nel banco di prova. Il codice inquadrato dal
partecipante apre lo stesso `/a/<slug>` verificato dalla prova ospite, senza
login. Si riusa l'export autorizzato di Menù e Quiz con l'origine
configurata. Una bozza, un programma sospeso o un altro account non
possono scaricare il file. A gestione spenta il download è negato ma
il codice già scaricato continua ad aprire il programma.

Verificare su loopback i tre file, decodificare il PNG in Chrome a
320 px e riaprire il programma per leggere orari e sala. Ripetendo il
download il PNG deve essere identico; nessuna scrittura o raccolta di
dati. L'handler rimane non montato nell'app. Fuori ambito: stampe reali,
modifica da pubblicato, attivazione, crediti e staging.

**Verificato in locale nel commit di questo incremento:** 93 test mirati
e una prova Chrome a 320 px su loopback con archivio simulato. PNG,
SVG e PDF A4 scaricabili; il PNG ripetuto è identico e decodifica
`/a/<slug>` sull'origine configurata. Export 404 per bozza, sospeso,
altro account, formato sconosciuto o gestione spenta. Lo stesso QR
scaricato apre il programma ordinato, con orari e sala, anche a
gestione spenta: nessuna scrittura o cookie. Regressioni Menù, Quiz
e Link passate; compilazione e audit superati. Non eseguito su
PostgreSQL reale, telefono fisico, stampa o staging.

Il prototipo Eventi copre in locale il flusso da bozza a programma
leggibile dal QR scaricato. Restano verifica dello schema PostgreSQL,
montaggio delle route e collaudo autorizzato; Eventi resta «In arrivo».
Il prossimo lavoro locale indipendente è Magazzino, partendo da una
scheda articolo privata senza movimenti o dati di disponibilità pubblici.

### Magazzino: compila e controlla la scheda di un articolo

Ramo locale `codex/qrfacile-magazzino` dalla base Eventi `469a359`.
Un addetto scrive il nome di un materiale e il codice che già usa in
magazzino; può aggiungere uno scaffale o una zona e una breve indicazione
per ritrovarlo. Controlla da telefono nome, codice, ubicazione e nota in
una scheda privata. Il codice resta testo, anche se comincia con zero;
non viene interpretato come EAN o usato per costruire un indirizzo.
Se dimentica nome o codice, l'editor indica cosa manca e ripropone gli
altri campi.

Riutilizzare i campi e il guscio di anteprima dei moduli. Verificare su
loopback a 320 px compilazione, correzione, ordine dei dati e testo lungo,
senza account reali, DB, cookie o risorse esterne nell'anteprima. Nessuna
route installata, nessun accesso ospite. Fuori ambito: persistenza, QR
stampabile, quantità, carichi e scarichi, ruoli di reparto, fornitori,
prezzi e GS1. La scheda non prende il posto del catalogo Wine o dei
servizi di stampa. `/warehouse` resta «In arrivo».

**Verificato in locale nel commit di questo incremento:** 27 test mirati
e una prova Chrome a 320 px su loopback. Codice mancante: 422 con nome,
scaffale e nota conservati. Anteprima: 200, codice `0007-AB` invariato e
dati nell'ordine previsto. Focus visibile da tastiera, nessun overflow
con nota lunga, cookie o richieste esterne; zero violazioni axe-core
4.10.2 WCAG 2.1 A/AA nell'anteprima. Compilazione e audit superati.
Nessuna route della scheda nell'app, nessun DB o staging. Prossimo
incremento: salvataggio e riapertura della scheda nel proprio account.

### Magazzino: salva e ritrova una scheda privata

Base locale `fb68864`. Il proprietario salva un articolo, lo ritrova
nel proprio elenco e aggiorna la posizione senza cambiare codice
interno o indirizzo della scheda. Può controllare l'anteprima da
telefono. Un altro account non può leggere o scrivere, e l'errore di
compilazione non sovrascrive i dati salvati. Le scritture richiedono
CSRF e l'area risponde 404 se il modulo è spento, anche per l'admin.

Si riusano l'editor privato e `qr_items` con `module='warehouse'`,
`qr_type='warehouse'` e stato `bozza`. L'indirizzo candidato
`/app/warehouse/qr/<slug>` è interno e non montato; non c'è alcun
prefisso pubblico per Magazzino. Verificare su loopback con archivio
simulato e due account: salvataggio, riapertura, aggiornamento,
codice con zeri iniziali, CSRF e isolamento. Fuori ambito: accesso
di reparto, QR accessibile da ospite, export, quantità, movimenti,
migrazioni reali, prezzi, GS1 e attivazione dello switch.

**Verificato in locale nel commit di questo incremento:** 73 test mirati,
3 di integrazione esclusi; una prova Chrome a 320 px su loopback con
archivio simulato. Creazione e modifica sullo stesso slug e indirizzo;
l'errore 422 conserva la posizione digitata senza sovrascrivere la bozza.
L'anteprima mostra il codice `0007-AB` e la nuova posizione, senza
overflow e con zero violazioni axe-core 4.10.2 WCAG 2.1 A/AA. CSRF
mancante 403; altro account, switch spento e lettore QR non montato 404.
Il lettore Link non serve schede Magazzino. Compilazione e audit
superati; PostgreSQL reale, telefono fisico e staging non verificati.
Prossimo incremento: collaudare un indirizzo QR interno leggibile
soltanto dal proprietario autenticato, senza accesso di reparto.

### Magazzino: abilita la lettura del QR solo al proprietario

Base locale `ea26075`. Dopo l'anteprima, il proprietario rende
disponibile la scheda completa alla lettura interna nel banco di prova.
La conferma con CSRF cambia lo stato una sola volta, senza cambiare
codice, dati o indirizzo. Aprendo `/app/warehouse/qr/<slug>` da telefono
vede codice e posizione; senza sessione viene rimandato al login sullo
stesso percorso. L'account di un'altra persona non vede la scheda,
anche se conosce l'indirizzo. Scheda in bozza o sospesa, oppure modulo
spento, non sono consultabili dal QR.

Si riusano conferma con lock, ruoli e login dell'app; la lettura cerca
soltanto una riga attiva dello stesso proprietario e modulo, senza
scritture, cookie aggiuntivi o statistiche. Verificare su loopback a
320 px il passaggio 404 → 200 per il proprietario, ripetizione senza
nuovi aggiornamenti, login prima della lettura e un secondo account
respinto. Lettura e conferma non sono montate nell'app. Fuori ambito:
accessi di reparto, pagina pubblica, modifica da attiva, download,
movimenti, attivazione dello switch e staging.

**Verificato in locale nel commit di questo incremento:** 77 test mirati,
1 di integrazione escluso; una prova Chrome a 320 px su loopback con
archivio e sessioni fittizie. Il proprietario passa da 404 a 200 sullo
stesso indirizzo, mantenendo codice e posizione. Una sola scrittura per
la conferma, nessuna per la lettura; replay 303 sullo stesso percorso.
Senza sessione: 303 al login con l'indirizzo interno come parametro di ritorno. Altro
account, gestione spenta e risolutore pubblico Link: 404; CSRF mancante:
403. Nessun cookie aggiuntivo, overflow o violazione axe-core 4.10.2
WCAG 2.1 A/AA nella lettura. Compilazione, audit e transazioni SQL
superati. PostgreSQL reale, telefono fisico e staging non verificati.
Prossimo incremento: export riservato del QR interno.

### Magazzino: scarica il QR interno senza esporre la scheda

Base locale `b7f4d99`. Il proprietario scarica PNG, SVG o PDF A4 di una
scheda resa disponibile nel banco di prova. Il codice contiene soltanto
l'indirizzo interno `/app/warehouse/qr/<slug>` dell'origine configurata,
non nome, ubicazione, codice articolo o credenziali. Il proprietario
autenticato apre la scheda; chi apre il codice senza sessione va al login
e un altro account non può né scaricare né leggere.

Riutilizzare formati, controllo proprietario e stato del QR condivisi.
Verificare su loopback i tre file, confronto dei PNG e decodifica a
320 px, quindi lettura con e senza la sessione autorizzata. Bozza,
sospeso e modulo spento negano l'export; nessuna scrittura o modifica
allo slug. L'handler non è montato nell'app. Fuori ambito: stampa,
lettura ospite, ruoli di reparto, giacenze, attivazione e staging.

**Verificato in locale nel commit di questo incremento:** 105 test mirati,
1 di integrazione escluso; una prova Chrome a 320 px su loopback con
archivio e sessione fittizi. PNG, SVG e PDF A4 scaricabili; il PNG
ripetuto è identico e decodifica soltanto l'origine configurata e il
percorso interno. Il proprietario apre la scheda (200), l'ospite
riceve 303 verso il login senza dati della scheda, l'altro account
riceve 404. Bozza, sospeso, formato sconosciuto o switch spento
negano l'export. Nessuna scrittura o cookie aggiunto. Compilazione,
audit e regressioni dei formati comuni superati.

Il prototipo Magazzino copre in locale il flusso da bozza a scheda
raggiungibile dal QR interno. Restano schema PostgreSQL, montaggio
delle route, telefono fisico, stampa e collaudo autorizzato; Magazzino
resta «In arrivo». Il prossimo lavoro locale è verificare la home sui
rami esistenti, riusando le modifiche già disponibili e mantenendo
separato il lavoro sulle etichette GS1/stampa.

### Home: verifica la precedenza delle schede sui rami esistenti

Chi prepara il rilascio deve verificare sul candidato esatto che chi
arriva sulla home trovi prima «Cosa vuoi fare con il tuo QR?». Ogni
scheda mantiene una sola azione primaria e segnala se il modulo è in
arrivo. La guida non pubblicata resta dentro Wine; la foto bottiglia
non deve diventare l'ingresso degli altri moduli. Il controllo confronta
la base Wine con l'anteprima GS1/stampa, senza unirle né duplicare le
vignette o i contenuti.

Rendere il controllo ripetibile su checkout esistenti, con SHA
esplicito e Chrome su loopback, alle larghezze 320, 390, 768, 1366,
2560 e 3840 px. Misurare ordine delle sezioni, vignette contenute,
assenza di overflow, accesso da tastiera, stato delle CTA e assenza
di violazioni axe gravi. Simulare la sola scelta di mostrare la
preview GS1 nell'app di prova. Fuori ambito: cambi al ramo GS1, home
parallela, pubblicazione del video, ordini, deploy o test su ambienti
reali.

**Verificato in locale nel commit di questo incremento:** controllo
riproducibile con `scripts/check_home_module_layout.py --checkout <root>
--sha <sha-completo> --chrome <chrome.exe> --axe <axe.min.js>`. Il
flag `--gs1-preview` cambia solo lo stato dell'app di prova su
loopback. Eseguite entrambe le letture con Chrome 158 e axe-core
4.10.2, senza toccare i checkout sorgente.

| Sorgente | Prima sezione | Esito |
|---|---|---|
| Wine PR #12 `c3c36f1`, Draft | Sei schede; foto bottiglia solo in `/wine` | PASS alle sei larghezze |
| GS1/stampa `4d48948`, preview simulata | Vetrina retroetichetta con bottiglia prima delle schede | FAIL sull'ordine alle sei larghezze |

In entrambi i casi: griglia 1/2/2/3/6/6 colonne, vignette contenute,
nessun overflow, CTA raggiungibili da tastiera, una sola primaria
Wine e cinque schede «In arrivo». Guida non pubblicata soltanto
in Wine; zero violazioni axe serious o critical. Nessuna prova
su staging. La home della worktree moduli è anteriore a quella
della PR Wine: non crearne una terza e non unire i rami.

**Decisione di collocazione:** per usare la vetrina GS1 nella home
comune, spostarla sotto le schede come anteprima Wine (massimo
due novità), senza anticipare ordini o tutorial. L'attuale
posizione in testa fa parte del lavoro GS1 separato: non è stata
modificata.

### Magazzino: correggi l'ubicazione senza ristampare il QR

Base locale `64fdca2`. Il proprietario ritrova una scheda con QR già
preparato nel proprio elenco, con stato «QR interno pronto». Corregge
lo scaffale e salva: dal PNG già scaricato si apre lo stesso indirizzo
e si vede la nuova posizione. La modifica non produce un altro QR,
non rende la scheda pubblica e non stravolge il controllo del
proprietario. Un errore lascia la vecchia posizione leggibile.

Riutilizzare l'editing da stato attivo già provato per Menù, con
diciture interne per Magazzino. Verificare su loopback a 320 px il
PNG identico prima/dopo, la lettura riservata, il rifiuto di un altro
account e della scheda sospesa, e il salvataggio senza cambio di slug
o stato. Restano fuori ambito attivazioni, ruoli di reparto, giacenze,
stampa fisica e modifiche ai rami Wine/GS1.

**Verificato in locale nel commit di questo incremento:** 81 test mirati,
4 di integrazione esclusi; una prova Chrome a 320 px su loopback con
archivio e sessione fittizi. La scheda con QR pronto si ritrova
nell'elenco. Dopo un 422 il QR mostra ancora lo scaffale precedente;
una sola modifica valida mostra la nuova posizione. ID, slug, stato
e PNG restano invariati. Altro account e scheda sospesa: 404; senza
sessione: 303 al login. Compilazione e audit superati. Non eseguito
su PostgreSQL reale, telefono fisico, stampa o staging.
La collocazione della vetrina GS1 resta una decisione separata.

### Magazzino: completa il giro della scheda con azioni reali

Base locale `91c82b6`. Il proprietario crea e salva la scheda, la
controlla, prepara il QR interno dalla scheda salvata e scarica il
file. Non deve conoscere gli indirizzi a mano né usare pulsanti
aggiunti dal test. Prima della preparazione vede soltanto il comando
protetto da CSRF; dopo vede apertura e download PDF, PNG e SVG.
Una scheda non valida, ancora non salvata o di un altro account non
mostra azioni utilizzabili.

Comporre le azioni nell'editor esistente con gli handler proprietari
già verificati. L'assemblaggio esplicito sostituisce l'editor base
solo nel banco di prova locale, senza aggiungere route alla
configurazione dell'app. Verificare su loopback a 320 px il giro
creazione → anteprima → preparazione → download del PNG → lettura
autenticata, senza HTML aggiunto dal test; il QR non apre dati
quando manca l'accesso. Fuori ambito: nuovi ruoli, quantità,
servizi di stampa, ramo GS1, deploy e attivazione.

**Verificato in locale nel commit di questo incremento:** 85 test mirati,
4 di integrazione esclusi; una prova Chrome a 320 px su loopback con
archivio e sessione fittizi. Il giro parte dall'elenco e usa i pulsanti
dell'editor per salvare, controllare, preparare e scaricare. Il PNG
decodifica lo stesso indirizzo interno; una sola riga e due scritture
(creazione e preparazione). CSRF mancante 403; altro account 404;
senza sessione 303 al login. Pannello senza overflow né violazioni
axe-core 4.10.2 WCAG 2.1 A/AA. Compilazione e audit superati. Il
router di prova non è montato nell'app; PostgreSQL reale, telefono
fisico e staging non verificati.

### Magazzino: collaudo ripetibile del QR dall'editor

Base locale `9958a9e`. Riprodurre il giro del proprietario con richieste
ASGI al router di prova, senza browser, server esterno o HTML fittizio.
Usare i token CSRF dei moduli effettivi: salvare, aprire l'anteprima,
preparare e riscaricare il QR dopo aver cambiato scaffale. Verificare che
il PNG conservi l'indirizzo interno, che ripetere la preparazione non
riscriva la scheda e che senza login o con un altro account i dati e i
download restino inaccessibili. Sessioni e articoli sono fittizi; la
variante PostgreSQL usa solo il database locale di test già previsto.

**Verificato in locale nel commit di questo incremento:** 93 test
mirati passati, 5 integrazioni saltate senza PostgreSQL di test. Il
giro ASGI simula soltanto sessioni e persistenza: un salvataggio, una
preparazione anche con doppio invio, un cambio di scaffale. Stesso
PNG prima e dopo, indirizzo configurato (non quello della richiesta),
nuova posizione visibile dallo stesso QR. CSRF mancante 403; altro
account 404; senza sessione 303 per scheda e download. Compilazione,
audit di sicurezza e controllo transazioni SQL superati. Nessun
collaudo su staging e nessuna attivazione del modulo.

### Magazzino: leggi il QR dopo il login, senza inquadrarlo di nuovo

Base locale `f2130a7`. Chi inquadra un QR interno da un telefono senza
sessione si autentica e torna direttamente alla scheda originaria. Il
proprietario vede l'ubicazione aggiornata; un altro account, pur avendo
effettuato correttamente l'accesso, non vede nulla della scheda.

Estendere il giro ASGI già esistente con il login reale e PostgreSQL 16
temporaneo, in ascolto solo su loopback, con utenti e schede fittizi.
Applicare le migrazioni esistenti di base e di login alla fixture. Provare
la riapertura dello stesso indirizzo protetto dopo il login, il QR invariato
dopo la modifica e l'assenza di movimenti crediti o scritture statistiche.
Non montare nuovi percorsi nell'app. Fuori ambito: telefono fisico, stampa,
accesso di reparto, cambi alle regole di autenticazione, attivazione e staging.

**Evidenza locale del 2026-12-09 (Europe/Rome):** sul candidato basato su
`f2130a7`, il primo giro con PostgreSQL 16.16 isolato ha riprodotto il
ritorno errato a `/app/start`: il form mostrava letteralmente `{esc(next)}`
nel campo nascosto. Il template ora inserisce il percorso interno con
escaping HTML. GET e POST riusano `safe_local_path`; la destinazione
predefinita per ruolo e i controlli di accesso non cambiano.

- PostgreSQL su `127.0.0.1`, base di test sintetica: 8 test passati,
  incluse 3 integrazioni e la migrazione che conserva i QR Link beta.
  Da sessione assente, il login torna allo stesso QR: proprietario 200
  con nuovo scaffale, altro account 404. Una sola scheda attiva, stesso
  PNG dopo la modifica, 0 movimenti crediti e 0 contatori scansione.
  Database di prova rimosso; cluster fermato.
- 17 test mirati senza database: percorso interno con query conservato,
  HTML escapato, percorso esterno scartato, destinazioni predefinite Wine
  e Link invariate. Compilazione e audit di sicurezza superati.
- La PR Wine #12 a `c3c36f1` contiene lo stesso campo non interpolato
  (riscontro solo nel sorgente); non è stata modificata. La correzione è
  nel ramo locale Magazzino. Staging, stampa e telefono fisico restano
  non verificati; il modulo non è attivo.


### Menù: dalla bozza a un QR stampabile con i comandi dell'editor

Base locale `b28f82d`. Il ristoratore salva e ricontrolla la carta,
pubblica l'ultima versione salvata e resta nell'editor: da lì apre il
menù che vedrà l'ospite oppure scarica il PDF per la stampa. Prima di
pubblicare non trova file da scaricare. Dopo, può aggiornare i piatti
senza far ristampare il codice. Non deve conoscere gli indirizzi a mano.

Collegare editor, pubblicazione, lettore ed export in un router di
prova non montato nell'app. Riutilizzare i controlli CSRF, la proprietà
e i generatori esistenti. Verificare su PostgreSQL locale isolato con
due account fittizi i comandi realmente esposti dall'editor, la lettura
senza login, la ristampa invariata dopo un aggiornamento e la regressione
dei QR Link beta. Fuori ambito: prezzi, allergeni, ordini, crediti,
modifiche alla home, attivazione, stampa fisica o staging.

**Verificato in locale nel commit di questo incremento:** 45 test mirati
e 3 integrazioni su PostgreSQL 16.16 isolato (`127.0.0.1`, base fittizia
`qrfacile_test_menu`, poi rimossa). I comandi reali passano da anteprima
privata a pubblicazione e ritorno all'editor; doppia conferma, una sola
scheda. PDF/PNG/SVG scaricabili solo dal proprietario, CSRF mancante 403,
altro account 404. Dopo un 422 il vecchio piatto rimane visibile; dopo una
modifica valida lo stesso PNG apre la carta aggiornata. Nessun cookie
per gli ospiti, nessun addebito o contatore. Il QR Link beta mantiene il
redirect 302; i due prefissi non si scambiano le schede.

Chrome 158 a 320 px sui due stati reali dell'editor: 320 px di contenuto,
focus visibile su «Pubblica il menù» e «Scarica PDF per la stampa», zero
violazioni axe-core 4.10.2 WCAG 2.1 A/AA nel pannello e nessun errore JS.
Import dell'app base e audit superati: nessuna route di pubblicazione,
lettura o download Menù montata. Il modulo resta «In arrivo»; telefono
fisico, stampa e staging richiedono ancora un collaudo autorizzato.


### Quiz/Formazione: pubblica e ritrova il PDF senza cambiare il quiz

Base locale `423dee3`. Il formatore salva e prova la verifica; da lì
usa il comando di pubblicazione e torna nell'elenco o nell'editor per
scaricare il QR. Un quiz pubblicato resta ritrovabile dal proprietario
con titolo e link allo stesso indirizzo, ma non è più modificabile.
Il partecipante apre il codice, risponde e legge il risultato senza login.

Separare lettura e modifica dello stato pubblicato nella base comune.
Comporre le azioni usando i gestori esistenti, solo nel router di collaudo.
Verificare su PostgreSQL locale isolato con due account fittizi: bozza
e anteprima, doppia conferma senza duplicazione, elenco, download e
risposta, rifiuto della modifica da pubblicato e dell'altro proprietario.
Controllare la tastiera a 320 px sui nuovi comandi. Fuori ambito: versionare
quiz pubblicati, nominativi, tentativi persistenti, pagamenti, nuove
statistiche, attivazione, stampa fisica o staging.

**Verificato in locale nel commit di questo incremento:** 71 test mirati
e 2 integrazioni su PostgreSQL 16.16 isolato (`127.0.0.1`, base fittizia
`qrfacile_test_quiz`, poi rimossa). L'anteprima dà 2/2; due conferme
producono una sola scheda. Il formatore ritrova il quiz nell'elenco,
scarica il PDF e un PNG identico al secondo download. La scheda non
offre più il salvataggio; una richiesta diretta di modifica e l'accesso
di un altro account sono 404. CSRF mancante 403. L'ospite legge e
risponde dallo stesso `/q/<slug>` anche quando si spegne la gestione
nel banco di prova: invio incompleto 422, completo 2/2. Nessun cookie,
addebito o contatore; `/d/` non serve il quiz.

Chrome 158 a 320 px sui comandi reali di bozza e pubblicato: focus
visibile, nessun overflow, zero violazioni axe-core 4.10.2 WCAG 2.1
A/AA nel pannello e nessun errore JS. Import dell'app base e audit
superati; le route di collaudo non sono montate. Il nuovo componente
`public_qr_workflow` riusa gli handler ed è predisposto per Eventi.
Quiz resta «In arrivo»; telefono fisico, stampa e staging non verificati.


### Eventi: correggi un cambio di sala senza ristampare il QR

Base locale `469a359`. L'organizzatore salva il programma, controlla
l'anteprima, pubblica e scarica il PDF per la stampa. Quando cambia una
sala, riapre il programma già pubblicato e salva. Chi ha il QR precedente
legge subito la sala nuova, allo stesso indirizzo e senza login. Dati non
validi non sostituiscono il programma già visibile.

Riutilizzare il componente di collaudo QR di Quiz e la modifica dopo
pubblicazione già usata da Menù. Abilitare la modifica solo nel router
di prova Eventi, non montato nell'app. Verificare su PostgreSQL isolato:
anteprima, pubblicazione, stampa simulata, salvataggio valido e non
valido, due account fittizi, PNG invariato e lettura ospite; a 320 px,
verificare tastiera e nuovi comandi. Fuori ambito: calendario Link,
iscrizioni, biglietti, votazioni, crediti, cambio di schema, stampa
fisica, attivazione e staging.

**Verificato in locale nel commit di questo incremento:** 40 test mirati
e 2 integrazioni su PostgreSQL 16.16 isolato (`127.0.0.1`, base fittizia
`qrfacile_test_eventi`, poi rimossa). I comandi reali portano da bozza e
anteprima al PDF; la doppia conferma lascia una sola scheda. Altro
account 404 e CSRF mancante 403. Un orario non valido dà 422 e non
tocca il programma pubblico; «Sala blu» → «Sala verde» è visibile sullo
stesso `/a/<slug>` con ID, stato e file PNG invariati. A gestione spenta
il programma resta leggibile, senza cookie, addebiti o contatori.

Chrome 158 a 320 px sui comandi reali prima e dopo la pubblicazione:
focus visibile, nessun overflow, zero violazioni axe-core 4.10.2 WCAG 2.1
A/AA nel pannello e nessun errore JS. Compilazione, audit e import base
superati. Il componente condiviso e l'helper ASGI sono identici a quelli
di Quiz `769180b`. Nessuna route del collaudo montata nell'app. Eventi
resta «In arrivo»; telefono fisico, stampa e staging non verificati.
