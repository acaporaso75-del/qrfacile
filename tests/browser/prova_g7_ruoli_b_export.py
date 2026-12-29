"""Studio e collaboratore: i file del QR e tutte le righe del controllo finale, con le prove gia' scritte per gli altri ruoli."""
from __future__ import annotations

import prova_cantina_percorso
import pytest
from aiuti_cantina import al_passo  # noqa: F401 - fixture
from aiuti_etichette import prepara as prepara_di_base  # noqa: F401 - fixture
from area_g5_ruoli_app import cantina, collaboratore, db, incarico, nav, persona, prepara, ruoli, solo  # noqa: F401 - fixture comprese
from prova_collaboratore_export import prova_scarica_i_file  # noqa: F401

pytestmark = pytest.mark.area("g7_ruoli_b_export")
chi = ruoli("studio", "collaboratore")

prova_righe_del_controllo_finale = solo(prova_cantina_percorso.prova_righe_del_controllo_finale, "stato", ["ingredienti"])
