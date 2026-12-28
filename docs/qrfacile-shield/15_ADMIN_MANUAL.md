# Manuale amministratore

Nel pannello Admin aprire QRFACILE Shield. La voce appare con modulo attivo dopo il riavvio controllato del solo ambiente di test. Non interpretare il numero di scansioni come numero di pubblicazioni. Se l'ultimo heartbeat supera cinque minuti la scheda antivirus indica non verificabile.

Filtrare oggi, 7 o 30 giorni per tipo, identificatore o QR e gravità. I conteggi della coda e delle sospensioni sono correnti. L'esportazione contiene solo conteggi del periodo, senza URL, dettagli di file o clienti. Copiare l'identificatore dell'incidente da riesaminare. Le operazioni richiedono CSRF e codice monouso. Le chiavi individuali e lo stato anti-riuso devono essere predisposti privatamente in QRFACILE_ADMIN_OTP_DIR e QRFACILE_ADMIN_OTP_STATE, con permessi minimi su host unico.

* P1/P2. Sospendere dal pannello segnalazioni e conservare la traccia. Per un URL confermato inserire la regola di blocco e verificare la destinazione pubblica. Una chiusura dell'incidente non riattiva il QR.
* P3. Esaminare la richiesta in ambiente separato. Non aprire URL sospetti con il browser amministrativo. Per URL già rilevato dello stesso proprietario è possibile un'eccezione di 24 ore, subordinata alle regole di blocco. Ripetere il salvataggio. Una segnalazione senza conferma richiede valutazione umana.
* File sospesi. Dopo il recupero del servizio scegliere Nuova scansione. Se pulito richiedere un nuovo caricamento. Nessun rilascio automatico del file trattenuto. Non esportare i campioni.
* Ricorso. Usare il canale di assistenza esistente, verificare identità e titolarità. Collegare il caso all'incidente e approvare la versione Link tramite numero. Verificare nuovamente prima di pubblicare. Il ciclo di ricorso completo non è automatizzato.
* P4. Verificare il recupero e la consegna effettiva degli eventi. Riprova consegna riapre solo eventi esauriti. Nessuna email o WhatsApp reale in questo branch.

## Etichette vino approvate in laboratorio

Funzione facoltativa riservata alla pagina /e/. Richiede ENFORCE, SHIELD_WINE_ENABLED=1, migrazione aggiornata e SHIELD_WINE_KEY casuale dedicata di almeno 32 byte in un gestore di segreti. Usare la stessa chiave su tutte le istanze. Le pagine GS1 con identificazione distinta del lotto e le anteprime mantengono il comportamento originario.

1. Un amministratore abilitato alla cantina apre Etichette vino e inserisce il codice del QR attivo. Il server rigenera italiano e inglese nello stesso stato del database. Verificare entrambe le pagine e le informazioni ambientali. La copia è autonoma e non include foto, loghi, widget dinamici o script.
2. Confermare con OTP solo dopo il riesame. Una modifica fra anteprima e conferma richiede una nuova lettura. Il sistema ricontrolla la pubblicabilità e registra la versione approvata e l'operatore.
3. Per lo stesso lotto, le modifiche successive non sono visibili su /e/ fino alla nuova approvazione. Attenzione alle correzioni urgenti. Prima di abilitare la funzione definire chi approva le variazioni. Cambio lotto o annata utilizza il percorso ordinario senza applicare la copia precedente. La sospensione del QR prevale.
4. Se la copia più recente fallisce il controllo di integrità, viene provata la precedente con la stessa identità. Due copie invalide o chiave assente producono 503 sulle pagine interessate. Verificare chiave e backup prima di riapprovare. Non spegnere la funzione per aggirare un blocco.
