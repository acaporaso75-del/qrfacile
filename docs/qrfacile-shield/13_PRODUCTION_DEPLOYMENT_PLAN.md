# Piano futuro, non eseguito

1. Isolare staging su risorse adeguate. Confermare versione corrente e schema, capacità e backup ripristinabile. Ripetere collaudo su copie sintetiche con reale topologia di proxy, cookie, storage e ruoli.
2. Risolvere i blocchi di 14. Preparare quarantena e socket come in 04. Validare il piano di ripristino con tutte le sospensioni. Confermare esito CI sull'esatto commit.
3. Solo dopo approvazione di merge e finestra di produzione, applicare migrazione additiva, installare versione inizialmente spenta, quindi osservare in MONITOR su un'istanza pilota separata senza scaricare il traffico cliente su ambienti di test.
4. Attivare ENFORCE per un perimetro instradato e approvato. Osservare P95, falsi positivi, code, errori dei parser e aggiornamenti. I flag sono per processo, non per singolo tenant. In caso di regressioni seguire 12.
5. Estendere per gradi. Nessuna attivazione automatica dei canali o della scansione storica.

SHIELD_ENABLED=0 o DISABLED escludono middleware e dashboard al riavvio. MONITOR osserva gli esiti e lascia proseguire anche controlli non conclusivi, mantenendo i vincoli tecnici e il rifiuto antivirus esplicito. Non usarlo come protezione né come rollback di contenuti trattenuti. ENFORCE richiede il completamento dei controlli. Componenti disabilitati non equivalgono a esito pulito. Alcune normalizzazioni immagini e intestazioni agiscono anche a flag spento. Configurazioni in scripts/shield.env.example.
