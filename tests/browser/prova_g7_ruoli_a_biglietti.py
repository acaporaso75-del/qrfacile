"""Biglietti da visita di studio, collaboratore, azienda e amministratore: bozza, pubblicazione, sospensione, stampa."""
from __future__ import annotations

import pytest
from area_g7_ruoli_a import ALTRI, cantina, nav, ruoli  # noqa: F401 - fixture comprese
from prova_biglietti import (  # noqa: F401 - prove rifatte per ogni ruolo
    prova_collega_con_lo_stesso_stile,
    prova_nuovo_biglietto_fino_alla_pubblicazione,
    prova_pdf_non_stampabile,
)

pytestmark = pytest.mark.area("g7_ruoli_a_biglietti")
chi = ruoli(*ALTRI)
