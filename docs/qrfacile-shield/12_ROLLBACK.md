# Ripristino conservativo

1. Prima di un futuro rilascio, salvare versione applicazione, configurazione, snapshot coerente del DB e media separati, verificare ripristino in ambiente isolato. Conservare elenchi di sospensioni e regole attive. I backup di catalogo non bastano.
2. Congelare modifiche a QR e upload nuovi all'ingresso applicativo. Preservare lettura delle etichette già attive. Fermare il timer dedicato e drenare le operazioni in corso.
3. Prima di togliere il filtro, applicare le sospensioni confermate anche allo stato nativo delle destinazioni interessate e verificarle tramite entrambi i percorsi stampati. Per blocchi globali, domini o media non traducibili in sospensioni native mantenere il controllo applicativo attivo. Non eseguire un downgrade che rimuova l'unico blocco.
4. Ripristinare codice compatibile, conservare schema additivo e outbox. Nessuna copia dalla quarantena alla directory pubblica. Riesaminare file sospesi tramite nuova scansione e upload autorizzato. Mai restaurare in blocco un vecchio DB sul servizio attivo.
5. Confrontare tenant, hash, stato e approvazione della versione precedente. Il ripristino Link richiede una nuova decisione e non riattiva il QR. Verificare redirect vietati, crediti invariati, vCard, download, QR vino e coda prima di riaprire le scritture.

Collaudato ripristino di destinazione con autorizzazione, rifiuto cross-tenant e di URL bloccato. Il downgrade è stato verificato con dati sintetici e schema minimo.

## Ripetere la prova 32

Nel laboratorio di 09 usare Python 3.12 e strumenti PostgreSQL 16 nel PATH. Il ruolo qa deve poter creare database nel cluster isolato. Preparare solo un archivio fidato del codice precedente, verificarlo e passare il relativo SHA-256. La prova crea schema e database casuali da conservare solo nel laboratorio.

```sh
git archive --format=tar.gz -o ../pre-shield.tar.gz 65b989e qrfacile_app main.py static templates requirements.txt
sha256sum ../pre-shield.tar.gz
python scripts/shield_restore_qa.py ../pre-shield.tar.gz "$SHA256_VERIFICATO"
```

Backup pg_dump dello schema utenti e QR sintetici prima della migrazione, PNG separato, avvio di Uvicorn su loopback con ENFORCE, blocco e verifica di quattro risposte. pg_restore su un nuovo database e ripristino del codice e del PNG in una cartella nuova. Prima di aprire HTTP, riconciliazione obbligatoria di ID, tenant, slug e destinazione per trasferire la sospensione. Un nuovo processo con codice precedente restituisce 302, 404, 200 e 404. La prova non autorizza il downgrade su dati aziendali.

Prima di un downgrade controllare le etichette fissate. Disattivare il flag riporta il rendering ai dati correnti e potrebbe esporre modifiche non approvate. Mantenere il percorso protetto fino alla riconciliazione delle due lingue e delle sospensioni. Ripristinare la chiave separatamente dal DB tramite il gestore autorizzato. La prova 32 non comprende la rotazione della chiave delle etichette.
