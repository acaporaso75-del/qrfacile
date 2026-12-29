"""Studio grafico con un vino affidato: le prove del collaboratore, dal cruscotto al file del QR."""
from __future__ import annotations

import pytest
from aiuti_collaboratore import altra_cantina, incarico  # noqa: F401 - fixture condivise
from aiuti_etichette import prepara  # noqa: F401 - fixture condivisa
from area_g5_ruoli_app import collaboratore, nav, persona, ruoli  # noqa: F401 - fixture
from prova_collaboratore import prova_pagine_riservate, prova_ricerca_etichette, prova_ricerca_nel_cruscotto  # noqa: F401
from prova_collaboratore_export import (  # noqa: F401
    prova_file_dalla_pagina_finale, prova_immagine_dell_etichetta, prova_invio_riservato_alla_cantina,
)
from prova_collaboratore_lotti import (  # noqa: F401
    creatore, prova_crea_il_lotto, prova_crea_il_vino, prova_crea_l_etichetta, prova_nuovo_lotto_dal_cruscotto, prova_qr_finiti,
    prova_scelta_della_cantina, prova_senza_permesso_di_creare,
)
from prova_collaboratore_vino import (  # noqa: F401
    prova_controllo_senza_pubblicazione, prova_foto, prova_ingredienti_e_allergeni, prova_link_del_collaboratore,
    prova_nutrizione_e_imballaggi, prova_pubblicato_senza_ritiro, prova_storico_delle_verifiche, prova_ultima_sezione_dei_dati,
    prova_vino_senza_etichette,
)
from prova_etichette import tabella_storico  # noqa: F401 - fixture automatica
from prova_g4_accesso_vino_nuovo import prova_dal_cruscotto_alla_prima_etichetta  # noqa: F401

pytestmark = pytest.mark.area("g5_ruoli_app_studio")
chi = ruoli("studio")
