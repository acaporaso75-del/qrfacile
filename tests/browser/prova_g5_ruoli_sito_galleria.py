"""Galleria degli otto moduli nella home, premuta da chi e' gia' entrato."""
from __future__ import annotations

import prova_g4_galleria
import pytest
from area_g5_ruoli_sito import arrivi_da_collegato, chi, controllo_da_collegato, copia, nav  # noqa: F401 - fixture comprese
from prova_g4_galleria import moduli_accesi  # noqa: F401 - fixture

pytestmark = pytest.mark.area("g5_ruoli_sito_galleria")

prova_collegamenti = copia(
    prova_g4_galleria.prova_collegamenti,
    voci=lambda chiave: arrivi_da_collegato(prova_g4_galleria.voci(chiave)),
    controlla_arrivo=controllo_da_collegato(prova_g4_galleria.controlla_arrivo))
