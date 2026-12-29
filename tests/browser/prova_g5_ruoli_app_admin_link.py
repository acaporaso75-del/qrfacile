"""Amministratore con la cantina scelta: gli stessi collegamenti del percorso del vino provati dalla cantina."""
from __future__ import annotations

import prova_collaboratore_vino
import prova_etichette
import prova_tipografia
import prova_vino_collegamenti
import pytest
from aiuti_cantina import al_passo  # noqa: F401 - al_passo e' una fixture condivisa
from aiuti_etichette import STUDI
from aiuti_etichette import prepara as prepara_di_base  # noqa: F401 - fixture
from area_g5_ruoli_app import cantina, collaboratore, db, incarico, nav, persona, prepara, ruoli, solo  # noqa: F401 - fixture comprese
from prova_cantina_percorso import (  # noqa: F401 - prove della cantina, rifatte dall'amministratore
    prova_apri_pagina_pubblica, prova_consiglio_del_cruscotto, prova_continua_compilazione, prova_continua_se_lo_script_non_parte,
    prova_passo_del_primo_vino, prova_righe_del_controllo_finale, prova_riquadro_del_vino,
)
from prova_etichette import prova_link_delle_etichette, stato, tabella_storico  # noqa: F401 - fixture comprese
from prova_g4_vino_percorso import prova_continua_dal_cruscotto, prova_pulsante_nella_scheda_del_cruscotto  # noqa: F401
from prova_vino_collegamenti import (  # noqa: F401
    prova_link_del_controllo_finale, prova_link_della_cantina, prova_secondo_vino_visibile_solo_nella_sua_etichetta,
)

pytestmark = pytest.mark.area("g5_ruoli_app_admin_link")
chi = ruoli("admin")
VISTA_ADMIN = "Ogni riquadro mostra chi è collegato"
# Non previsti per l'amministratore: che manchino lo verifica prova_g5_ruoli_app_permessi.
ALTROVE = ("/app/dashboard?view=full", "/app/winery/settings#invite-studio")

prova_link_della_tipografia = solo(prova_tipografia.prova_link_della_tipografia, "caso", ["ricerca", "export"])
prova_link_del_collaboratore = solo(prova_collaboratore_vino.prova_link_del_collaboratore, "caso", ["fine", "foto"])


@pytest.fixture(autouse=True)
def testi_per_l_amministratore(monkeypatch, cantina):  # noqa: F811
    """Dove la cantina trova «Invita uno studio» l'amministratore trova la vista di tutti i collegamenti.

    «Crea subito un lotto» porta con se' la cantina scelta, che per la cantina e' sempre la sua."""
    con_la_cantina = {"Crea subito un lotto": f"/app/new-wine?winery_id={cantina['cantina_id']}"}
    for prove in (prova_vino_collegamenti, prova_etichette, prova_tipografia):
        for caso, (*inizio, voci) in list(prove.CASI.items()):
            monkeypatch.setitem(prove.CASI, caso, (*inizio, [
                (nome, con_la_cantina.get(nome, href), VISTA_ADMIN if testo == STUDI else testo, *resto)
                for nome, href, testo, *resto in voci if href not in ALTROVE]))
