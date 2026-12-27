# QRFacile AI • sperimentazione riservata

Solo APP_ENV=staging, PAYPAL_MODE=sandbox e QRFACILE_AI_STUDIO=1. Accesso mobile dietro proxy privato Tailscale riservato al profilo autorizzato. Su altri ambienti non registrare le rotte. Nessun aggiornamento del listino o degli ordini. La scelta a zero euro è una simulazione senza diritti acquistati.

## Scheda di utilizzo
MiniLM multilingue eseguito in locale classifica la descrizione per somiglianza semantica con otto direzioni artistiche. La grafica è prodotta da tre impaginazioni controllate. I nomi delle varianti e le palette sono suggerimenti. Non genera foto, codice o contenuti normativi. Foto dimostrative sintetiche, caricamenti facoltativi. Rischi di pertinenza e contrasto da controllare a vista. Il cliente può cambiare descrizione, colore, testi e immagini, rigenerare, respingere o ripristinare. La scelta è una bozza privata per account e modulo. Nessun dato pubblicato o elaborato da provider remoti. Non è previsto accesso alle bozze delle aziende delegate. Un solo profilo condiviso tra i moduli dello stesso account.

## Riproduzione tecnica
- Applicare sql/2026_ai_studio_staging.sql al solo DB verificato di staging. Prevedere backup e verifica di ripristinabilità prima delle scritture.
- Usare un percorso isolato di dipendenze su Linux Python 3.13 con onnxruntime 1.32.0, numpy 2.5.5, tokenizers 1.0.1, flatbuffers 26.12.11, protobuf 7.37.1, packaging 26.4, sympy 1.14.0 e mpmath 1.4.1.
- QR_AI_MODEL deve contenere model_quantized.onnx e tokenizer.json dal repository Xenova/paraphrase-multilingual-MiniLM-L12-v2 alla revisione indicata in ai_design.MODEL. SHA256 rispettivamente 66fc00f5f29afcaff34092e1bdd20008ca3918265a82fb9695a551e510cc4ebc e b60b6b43406a48bf3638526314f3d232d97058bc93472ff2de930d43686fa441. Nessun download al runtime.
- Prova: /ai-demo/link, poi /app/ai/link con account di prova. Il registro ai_studio_designs conserva data, utente, modello e versione, input, proposte e decisioni. Asset normalizzati in ai_studio_assets. Solo dati sintetici. Le revisioni restano nel DB di staging fino alla rimozione dell'account o alla bonifica autorizzata. Definire durata, cancellazione e registro operativo prima di qualsiasi uso reale. Nessuna transazione su PayPal.
- Per disattivare, rimuovere l'override dedicato del solo listener mobile e riavviare quel listener, preservando i dati. Eseguire i test in tests/test_ai_design_staging.py e verificare la separazione fra due account. Prima di ogni pubblicazione occorre collegare la scelta alle entità reali, validare i contenuti per modulo, verificare accessibilità e completare la revisione sicurezza e privacy.

Per le prove private impostare QRFACILE_PRIVATE_ORIGIN uguale a APP_BASE_URL sul listener Tailscale. Lasciare la variabile assente in produzione.
