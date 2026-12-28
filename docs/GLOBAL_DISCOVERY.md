# QRFacile · Rilascio delle guide internazionali

Il catalogo pubblico si trova in qrfacile_app/guide_content.py. Ogni lingua ha una guida di confronto e otto casi d’uso. I nomi e gli indirizzi delle lingue sono stabili. Per mantenere i collegamenti reciproci, aggiornare tutte le lingue nella stessa modifica. Le guide riguardano il prodotto, senza tradurre il pannello o abilitare vendite estere. Verificare testi e disponibilità con un referente per mercato prima delle campagne.

## Collaudo

- Eseguire `python -m pytest -q tests/test_global_discovery.py tests/test_public_discoverability_check.py tests/test_home_module_chooser.py`.
- Verificare in staging sull’esatta revisione concordata. Usare `python scripts/check_public_discoverability.py --base-url https://HOST-STAGING` solo se accessibile in modo riservato. Conservare i canonical di produzione. Non esporre lo staging ai motori.
- Privacy e Termini sono documenti di consenso. Il controllo ammette l’assenza del JSON-LD solo per i due HTML pubblicati con impronta esatta. Non aggiornare le impronte automaticamente.
- Verificare che la distribuzione includa static/qr-guides.css e static/scopri. Le guide non usano JavaScript o tracciatori esterni.
- Per la produzione rieseguire il controllo su https://www.qrfacile.it e confrontare /healthz con la revisione autorizzata. Verificare i percorsi pubblici su entrambi gli host. Usare il canonical www. Un eventuale redirect al proxy va limitato a GET e HEAD sui percorsi della sitemap. Escludere link stampati, callback, moduli, API, upload e aree autenticabili.
- Ripristino tramite la precedente release validata con i relativi statici. Nessuna migrazione. Ricontrollare le pagine legali e i QR esistenti.

## Motori e misurazione

Verificare la proprietà di qrfacile.it in Google Search Console e Bing Webmaster Tools. Inviare https://www.qrfacile.it/sitemap.xml solo dopo il collaudo di produzione. Controllare i sei indici e una guida per lingua con Ispezione URL. Annotare canonical scelto, ultima scansione, indicizzazione ed eventuali esclusioni.

IndexNow usa un valore pubblico dedicato QRFACILE_INDEXNOW_KEY di 8–128 caratteri alfanumerici o trattini, uguale sul server e sul client di rilascio. Non riutilizzare credenziali. Il file di verifica viene servito alla radice solo se configurato. Eseguire dalla radice `python -m scripts.notify_indexnow` per simulare. Usare `python -m scripts.notify_indexnow --submit` una sola volta dopo pubblicazione e controlli. La conferma HTTP indica ricezione. Non ripetere l’invio senza modifiche.

Al lancio e dopo 7 e 28 giorni esportare da Search Console e Bing impressioni, clic e pagine indicizzate per lingua, Paese e modulo. Separare le query con marchio. Verificare LCP, INP e CLS al 75º percentile su mobile e desktop, registrando eventuale insufficienza dei campioni.

Per ogni guida provare la domanda locale senza il marchio in una nuova ricerca su ChatGPT, Gemini, Copilot e Perplexity. Registrare data, mercato, motore, domanda, citazione effettiva, URL e accuratezza della disponibilità commerciale. Distinguere citazione, semplice menzione e assenza. Non raccogliere dati dei visitatori dei QR.

Riferimenti [Google](https://developers.google.com/search/docs/specialty/international/localized-versions) e [IndexNow](https://www.indexnow.org/documentation).
