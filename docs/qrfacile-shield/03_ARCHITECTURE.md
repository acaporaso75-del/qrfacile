# Architettura e superfici applicative

Pacchetto Python qrfacile_app/shield nello stesso processo FastAPI. PostgreSQL con psycopg, query parametrizzate e migrazioni SQL versionate. ClamD locale separato per privilegi e memoria. Un timer esegue lavoro differibile. Non occorre esporre un motore antivirus in rete. Per un riuso futuro estrarre validate, evaluate e il contratto eventi, lasciando autorizzazione, sessione e transazioni all'applicazione chiamante.

| Superficie | Percorso logico | Controllo e punti ancora aperti |
|---|---|---|
| Wine, immagini etichetta e cantina | wine_images_ui, label_media_ui, winery_logo_ui, media, media_labels, uploads_routes | multipart, ricodifica, asset in storage. I file storici restano invariati |
| Schede, social, loghi, foto, promozioni | business_card_ui, marketing_ui, social_avatar, smartcard_ui | media in profilo, bozza e pubblicato. Controllo URL sui valori web espliciti in creazione, modifica e ripresa |
| Studio AI e prova | ai_studio e ai_trial | foto e logo multipart, asset DB. Verificare anche generazioni non multipart |
| GS1 | gs1_ui | import XLSX e prova PDF. Limiti ZIP e controllo applicativo dei fogli |
| Link | modules/link/app_ui, modules/content_types e modules/public | file PDF, gallery, mini-pagina, vCard, eventi, menu, quiz, recensioni, WhatsApp e WiFi. URL espliciti esaminati. I link generati da campi non URL e i moduli verticali richiedono ulteriori prove |
| Redirect storici | external_qr_ui, external_target, historic_paths, public | proprietario e admin, creazione, cambio destinazione, compatibilità dei percorsi stampati e precedenza vino |
| Servizi interni | internal_api, internal_auth, publish_routes, secure_publish_ui, bulk_tools, scripts | verificare separatamente import, scritture dirette, job e API non multipart |
| Account | auth_core, email_verification_ui, collaboration, module_plans, annual_packages, credits, checkout, paypal, audit | mantenuti listini, fatturazione, regole crediti e storico esistenti |

Il controllo multipart avviene prima del routing, con spool temporaneo, massimo 64 MiB per richiesta, 16 file, 20 MiB per file, 10 MiB per PDF e limiti di modulo più restrittivi. Copia privata con UUID e SHA-256, vincoli sul tipo effettivo, scansione, parsing e validazione, poi elaborazione applicativa. Una nuova scansione pulita non pubblica automaticamente. La quarantena è per account caricante. La corrispondenza tra editor, proprietario e organizzazione deve essere verificata per ogni delega. Il passaggio filesystem/database non è una transazione distribuita.

## Etichette vino

Il rendering /e/ di un vino attivo usa dati locali e conserva la continuità con avviso neutro se incompleto. La decorazione AI del vino è limitata alla fascia cromatica. Shield non aggiunge cookie, messaggi, tracking o chiamate esterne. Verificare anche il proxy, i log, gli asset e la conservazione prima di attestare la conformità dell'insieme. Per /e/ è disponibile su adesione esplicita una copia approvata con verifica di integrità. Vedi 15. Il database resta necessario e non è un archivio immutabile.

Riferimenti [articolo 119 del regolamento 1308/2013 consolidato](https://eur-lex.europa.eu/legal-content/IT/TXT/?uri=CELEX%3A02013R1308-20260318), [modifiche del 2026](https://eur-lex.europa.eu/eli/reg/2026/471/oj/eng) e [chiarimenti della Commissione](https://eur-lex.europa.eu/legal-content/IT/TXT/?uri=OJ%3AC_202301190). Tenere le informazioni elettroniche obbligatorie in ambiente neutro separato, senza raccolta o tracciamento dei dati degli utenti né comunicazione commerciale.

Separare in futuro pannello e istituzionale, etichette, landing promozionali, redirect e media su origini con cookie e policy indipendenti. Mantenere i percorsi storici mediante mapping interno senza cambiare i QR.

## Perimetro delle deleghe

La verifica della delega e l'anteprima richiedono la stessa cantina per vino ed etichetta. Resta necessario il doppio permesso studio e singola etichetta. Lo studio non pubblica. Il salvataggio della bozza di un biglietto condiviso verifica anche il proprietario letto all'apertura. La quota per attore rimane separata da quella del gruppo. Quando manca una cantina si aggrega per proprietario con ID negativo, anche per gli editor delegati. Sono spazi distinti dagli ID positivi delle cantine. Questo raggruppamento non ricostruisce un'organizzazione trasversale a più proprietari.
