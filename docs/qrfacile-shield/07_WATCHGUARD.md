# Matrice di riuso

| Livello | Valore possibile | Prova e limite |
|---|---|---|
| Endpoint WatchGuard | protezione di processo, file e comportamento sugli host licenziati | inventario postazione, copertura e versioni dei server da convalidare nel tenant |
| Firebox, Gateway AV, IPS, APT, DNS | filtraggio traffico secondo policy effettiva | installazione, licenze Linux, scadenze, API e log di questo servizio NON VERIFICABILI |
| ClamAV | scansione dei byte nella quarantena, firme e limiti | COLLAUDATO nel laboratorio isolato, nessuna attestazione sulla catena di aggiornamento online |
| Shield | decide se il nuovo oggetto può proseguire, applica versioni, tenant, sospensione e audit | test sintetici, accettazione integrata aperta |
| WAF/CDN | protezione HTTP e disponibilità del bordo | da valutare senza impatto sui dati di consultazione vino |

Il riuso evita una seconda licenza solo se l'inventario licenze conferma posti disponibili e compatibili. La [documentazione WatchGuard](https://www.watchguard.com/help/docs/help-center/EN-US/Content/EN-US/Endpoint-Security/monitor-threats/endpoint-risk-assessment-report.html) riporta compatibilità generica con altri prodotti, non certifica la coppia agente Linux e ClamD del progetto. Misurare doppia scansione, blocco file, aggiornamenti e CPU su copia dedicata prima di assegnare policy. Nessuna esclusione. Per eventuali eventi usare [log server ufficiali](https://www.watchguard.com/help/docs/help-center/en-US/Content/en-US/WG-Cloud/Devices/managed/configure_log_servers.html), minimizzare indirizzi e payload, separare i log Web dai flussi decisionali.
