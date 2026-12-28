# Costi incrementali • 28 dicembre 2026

USD di listino, imposte e cambio esclusi. Le celle ND richiedono dati aziendali. Non rappresentano un costo pari a zero. Nessun acquisto. Lavoro iniziale I = ore di installazione, integrazione e collaudo × tariffa interna + eventuale storage. M = ore mensili × tariffa + energia misurata + backup e dischi. R = costo mensile reputazione. H = eventuale nuovo contratto WatchGuard. Non sono disponibili tariffa interna, consumo incrementale, preventivo, sconti né copertura del contratto. Nessun totale omnicomprensivo dimostrabile.

| Scenario | Iniziale | Mensile | Annuale ricorrente | Valore e limite |
|---|---|---|---|---|
| A Shield + ClamAV | I | M+R | 12(M+R) | licenze aggiuntive locali 0, gestione interna |
| B A + WatchGuard esistente | I + configurazione ND | M+R se coperto | 12(M+R) se coperto | preferibile se posti e compatibilità confermati |
| C A + nuove licenze | I + attivazione ND | M+R+H | 12(M+R+H) salvo offerta | EDR endpoint, richiede preventivo |
| D A + WAF/CDN | I + onboarding ND | M+R+25 Pro o +250 Business | 300/3.000 mensilizzato o 240/2.400 anticipato oltre a 12(M+R) | una zona, valutare SLA e privacy |

[Cloudflare](https://www.cloudflare.com/plans/) distingue Pro e Business da Contract per impieghi critici. Nessuna modifica DNS. Licenza ClamAV open source, distribuzione e manuale su [ClamAV](https://docs.clamav.net/). Piano iniziale comune 2 vCPU e 4–8 GiB, 30 GiB oltre a quarantena. Non dimensionare un milione di QR dal solo conteggio. Spazio sospeso = upload/giorno × frazione sospesa × dimensione media × giorni trattenuti. Concorrenza da stabilire con prove di picco.

### Esempio mensile separato dalla previsione

Si ipotizzano 20 aperture per QR, 1 upload ogni 10 QR, destinazioni distinte pari al 20% dei QR, 30 ricontrolli per destinazione nel mese. Nessuna chiamata a ogni apertura. [Google Web Risk Lookup](https://cloud.google.com/web-risk/pricing) usato solo per simulazione, account senza Update, 100.000 richieste mensili gratuite poi 0,50 USD per mille. Nessun URL trasmesso.

| QR | Aperture | File | URL distinti | Lookup/mese | R mese | R anno |
|---:|---:|---:|---:|---:|---:|---:|
|1.000|20.000|100|200|6.000|0|0|
|10.000|200.000|1.000|2.000|60.000|0|0|
|100.000|2.000.000|10.000|20.000|600.000|250|3.000|
|1.000.000|20.000.000|100.000|200.000|6.000.000|2.950|35.400|

Update ha tariffazione diversa. computeDiff gratuito, conferme hashes.search 50 USD per mille, anche Lookup in combinazione segue quel listino. Non applicare la tabella a un progetto misto. Iniziare con A in staging, valutare B prima di C. D richiede studio distinto. I controlli locali orari del prototipo non sono chiamate Lookup.
