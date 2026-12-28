# Inventario pubblicabile

Rilevazione amministrativa in sola lettura tramite inventario hypervisor, guest agent, systemd, filesystem, elenchi pacchetti e Git. I dati identificativi, capacità, percorsi, backup e versioni installate restano nel fascicolo riservato. L'ingresso web, il runtime FastAPI e PostgreSQL hanno ruoli distinti. Lo staging aziendale condivide risorse con il servizio pubblico. Nessun ambiente di sviluppo dedicato identificato nel cluster.

Confrontati HEAD delle directory di servizio, scostamenti tracciati del pacchetto Python e hash del modulo principale. La base di sviluppo è main, successiva al ramo Git staging e all'installazione di staging. Non dedurre lo stato dello schema dai file SQL. I backup sono stati censiti da catalogo, nessun restore di macchina aziendale.

Prove su copia locale QEMU separata, rete user con restrict=on e solo porta di amministrazione su loopback. PostgreSQL dedicato e dati sintetici. Nessun dato di esercizio richiesto.
