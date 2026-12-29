"""Campagna di studio, collaboratore, azienda e amministratore: sospendere, riattivare e salvare la bozza."""
from __future__ import annotations

import pytest
from area_g7_ruoli_a import ALTRI, cantina, nav, ruoli  # noqa: F401 - fixture comprese
from prova_marketing import app_con_indirizzo_https, prova_sospendi_e_riattiva  # noqa: F401 - prova rifatta per ogni ruolo

pytestmark = pytest.mark.area("g7_ruoli_a_marketing")
chi = ruoli(*ALTRI)
