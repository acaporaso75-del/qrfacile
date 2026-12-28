# Decisioni e reputazione

Nessuna risoluzione DNS o connessione a destinazioni clienti. La verifica offline evita accessi SSRF anche su redirect. Non determina la catena HTTP reale. Qualsiasi verificatore futuro richiede isolamento egress, verifica IPv4/IPv6 pubblici a ogni salto, binding dell'indirizzo con TLS, limiti, assenza di cookie, credenziali e rendering. Non abilitare finch√© questi requisiti non sono provati.

Normalizzazione HTTP(S), IDNA, niente IP letterali, credenziali e porte non standard. Le regole BLOCKED su hash di URL o dominio precedono l'approvazione puntuale. VERIFIED richiede approvazione esatta, LOW_RISK √® un esito supportato dall'interfaccia. SUSPICIOUS per segnali come IDN non valutati, abbreviazioni, segnalazioni e cambi ripetuti. HIGH_RISK per cicli o catene eccessive nelle simulazioni. UNKNOWN in indisponibilit√† e REVIEW_REQUIRED senza evidenza. Nessuna fiducia automatica in HTTPS. In ENFORCE il cambio rifiutato conserva il payload. Versione locale valida 24 ore configurabili, aggiornamento periodico solo sulle destinazioni gestite. Regola di blocco controllata alla lettura. Per i QR legacy non versionati non si attribuisce un giudizio sicuro. La scansione completa pregressa richiede una campagna separata.

Soglie iniziali per minuto 5 scritture per account nuovo o data ignota, 20 per account maturo, 50 per organizzazione se presente. Cinque modifiche in dieci minuti richiedono riesame. La verifica email usa lo stato applicativo. Non tutte le scritture forniscono un identificativo organizzativo. Nessuna sospensione automatica da una singola segnalazione anonima.

| Fonte | Uso commerciale e dati | Stato |
|---|---|---|
| [Google Web Risk](https://docs.cloud.google.com/web-risk/docs/overview) | Lookup invia URL intero. Update usa liste locali e prefissi. [Quote](https://docs.cloud.google.com/web-risk/quotas) 6.000 SearchUris/min per progetto, prezzi in 11 | WebRiskFixture accetta risposte sintetiche .example. Nessuna chiave o rete |
| [PhishTank](https://www.phishtank.org/faq.php) | FAQ ammette uso commerciale API. Database orario, verificare disponibilit√† chiavi, termini di redistribuzione e quote effettive | import JSON locale verificato su fixture, solo segnalazioni verificate online. Blocco persistente da revocare con riesame. Nessun aggiornamento automatico |
| [URLhaus](https://urlhaus.abuse.ch/api/) | distribuzione malware, dump ogni 5 minuti, fair use e possibile contratto commerciale | da quotare, non sostituisce copertura phishing |
| [OpenPhish](https://openphish.com/terms.html) | uso commerciale subordinato ad autorizzazione contrattuale, frequenza e costo secondo piano | escluso il feed gratuito |
| WatchGuard | verificare licenze, condizioni API e trattamento dei log | nessun dato inoltrato |

Nessuna misura locale di falsi positivi, recall, SLA o disponibilit√† vendor. Non importare liste di terzi prima di verificare provenienza, aggiornamento, termini, procedura di revoca e falsi positivi.

Il termine di validit‡ di una versione locale Ë il minore tra la durata configurata e la scadenza della regola esatta. La stessa condizione vale al riesame e durante indisponibilit‡ del provider. Prova con eccezione di dieci minuti sia alla pubblicazione sia al controllo periodico.
