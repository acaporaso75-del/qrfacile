# Ripristino conservativo

1. Prima di un futuro rilascio, salvare versione applicazione, configurazione, snapshot coerente del DB e media separati, verificare ripristino in ambiente isolato. Conservare elenchi di sospensioni e regole attive. I backup di catalogo non bastano.
2. Congelare modifiche a QR e upload nuovi all'ingresso applicativo. Preservare lettura delle etichette già attive. Fermare il timer dedicato e drenare le operazioni in corso.
3. Prima di togliere il filtro, applicare le sospensioni confermate anche allo stato nativo delle destinazioni interessate e verificarle tramite entrambi i percorsi stampati. Per blocchi globali, domini o media non traducibili in sospensioni native mantenere il controllo applicativo attivo. Non eseguire un downgrade che rimuova l'unico blocco.
4. Ripristinare codice compatibile, conservare schema additivo e outbox. Nessuna copia dalla quarantena alla directory pubblica. Riesaminare file sospesi tramite nuova scansione e upload autorizzato. Mai restaurare in blocco un vecchio DB sul servizio attivo.
5. Confrontare tenant, hash, stato e approvazione della versione precedente. Il ripristino Link richiede una nuova decisione e non riattiva il QR. Verificare redirect vietati, crediti invariati, vCard, download, QR vino e coda prima di riaprire le scritture.

Collaudato ripristino di destinazione con autorizzazione, rifiuto cross-tenant e di URL bloccato. Non è stato collaudato il downgrade completo di applicazione, media e DB da backup.
