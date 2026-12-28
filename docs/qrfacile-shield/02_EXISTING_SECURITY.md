# Copertura e livelli di evidenza

PRESENTE indica un artefatto osservato. CONFIGURATO richiede impostazioni leggibili. OPERATIVO richiede riscontro a runtime. COLLAUDATO richiede una prova specifica. ASSENTE è limitato al perimetro indicato. NON VERIFICABILE identifica una lacuna di evidenza.

| Controllo | Evidenza | Limite |
|---|---|---|
| Sessioni, ruolo, CSRF, deleghe | PRESENTE nel codice | la delega varia per modulo |
| Filtri URL, limiti media, percorsi privati Link | PRESENTE | nessuna reputazione dimostrata da una regex |
| Segnalazione e sospensione QR Link | CONFIGURATO nel codice | la segnalazione pubblica non equivale a conferma |
| Scansione obbligatoria di ogni multipart nella base | ASSENTE come controllo centralizzato | controllo aggiunto dal branch |
| ClamD del laboratorio | COLLAUDATO su socket con fixture innocue ed EICAR | vedi 04 |
| FreshClam del laboratorio | COLLAUDATO tramite aggiornamento esterno al guest e trasferimento offline | rete isolata |
| Reputazione live, WAF esterno, protezione endpoint Linux, allarmi Marta reali | NON VERIFICABILE per Shield | nessun indicatore positivo desunto dall'inventario |

Il controllo statico di progetto ha restituito cinque avvisi su email_verified in business_card_ui.py. La lettura delle cinque istruzioni mostra predicati WHERE o condizioni di delega. Non assegnano il valore al campo. Nessun filtro dello strumento disabilitato.
