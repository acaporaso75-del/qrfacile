# Misure del laboratorio

Guest QEMU TCG 4 vCPU, 6 GiB assegnati, PostgreSQL 16 locale. SSD e carico non equivalenti allo staging condiviso. Test diretto della funzione link_public con apertura connessione, accesso al DB, restituzione di 302 senza seguire la destinazione. 5 riscaldamenti e 100 misure seriali per modalità, percentili nearest-rank in millisecondi. Nessun proxy, TLS esterno o traffico concorrente controllato.

| Prova | P50 | P95 | P99 | Delta P95 |
|---|---:|---:|---:|---:|
| Prima versione OFF |47,703|52,779|54,326| |
| Prima versione ON |76,634|91,727|95,773|+38,948|
| Query unificata OFF, suite concorrente |47,915|55,962|76,500| |
| Query unificata ON, suite concorrente |63,336|85,758|118,108|+29,796|
| Finale OFF |44,788|47,955|49,957| |
| Finale ENFORCE |58,794|66,536|72,220|+18,581|
| Ripetizione OFF |49,758|65,495|74,012| |
| Ripetizione ENFORCE |58,749|66,020|88,530|+0,525|

Eliminata la seconda connessione per il percorso /d/ e integrati stato, versione e blocchi nella query dei QR registrati. L'obiettivo inferiore a 20 ms è raggiunto nelle due misure finali. Non è stabile sotto carico. Su ripetizione 11,76 secondi a parete, CPU del processo Python 9,78 secondi inclusa inizializzazione, RSS massimo 65.780 KiB. ClamD circa 990.040 KiB RSS, circa un core durante caricamento firme. Al campionamento 1,4 GiB usati nel guest, 2,7 GiB sul volume laboratorio di 5,9 GiB, cluster di prova 90 MiB, quarantena 36 KiB. Root del laboratorio limitata, immagine non dimensionata per servizio persistente.

Singoli campioni dello script finale, incluso I/O e database: JPEG 640×480 223,49 ms, PNG 201,67 ms, PDF di una pagina 1.755,18 ms. Decisione locale con PostgreSQL 4,222 ms medi su 100 prove a connessione aperta. Outbox 8 messaggi in 557 ms, circa 14,4/s su ricevitore in memoria. Non è una misura di capacità sostenuta. Provare rete, pool, pendenze e ritardi del timer con carico rappresentativo prima di un rilascio.
