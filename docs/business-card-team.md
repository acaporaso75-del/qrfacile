# Biglietti per account cliente

L’attivazione richiede la migrazione iniziale business_cards_pilot e poi sql/2026_business_cards_team.sql. Eseguire il backup del database prima della migrazione. La seconda migrazione aggiunge una colonna facoltativa e un indice. Le schede precedenti restano senza delega.

Con QRFACILE_VCARD_PILOT=1 e QRFACILE_VCARD_CUSTOMERS=1, aziende, professionisti, cantine e studi con email verificata entrano dal Centro moduli. Impostare il dominio HTTPS corretto in QRFACILE_VCARD_BASE_URL e un segreto CSRF dedicato. Per tornare alla gestione riservata agli amministratori disattivare solo QRFACILE_VCARD_CUSTOMERS e riavviare il servizio. I QR pubblicati restano attivi. Non eliminare colonne o schede.

Il titolare può creare un biglietto per ciascuna persona riutilizzando stile e dati aziendali. Può delegare la bozza a un singolo account cliente verificato per scheda. Per assegnare la bozza occorrono email e codice comunicato dal collaboratore dalla propria area Biglietti. Svuotando il campo email revoca l’accesso. Nessuna email viene inviata. Verificare sempre le modifiche della bozza prima della pubblicazione. La pubblicazione e gli export riservati competono al titolare. Gli studi non ereditano accesso ai biglietti delle cantine loro associate.

Il PDF usa la versione pubblicata attiva, due pagine da 91 × 61 mm con TrimBox 85 × 55 mm e QR nero vettoriale. Controllare l’anteprima. Il fronte usa il logo o il nome aziendale. Il retro include nome, ruolo, azienda, recapiti, sito e indirizzo breve. Foto e link estesi sono digitali. Il PDF standard con font incorporati richiede conferma del profilo colore del fornitore e prova fisica. Non è certificato PDF/X. La grafica speciale con vernice selettiva resta una lavorazione separata.

Eseguire pytest sui due moduli test_business_card_team.py e test_business_cards.py. In staging creare tre account sintetici e verificare creazione, delega, conflitto di revisione, revoca, sospensione, isolamento e lettura dei QR da ciascun PDF. Non stampare QR di staging.

Il modulo non modifica i crediti, i pagamenti o i piani. Non applica limiti di listino.
