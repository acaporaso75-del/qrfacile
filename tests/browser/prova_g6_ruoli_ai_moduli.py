"""Grafica AI su Menù, Eventi, Quiz e Magazzino: riprenderla, applicarla, scaricare il QR e toglierla, per ogni ruolo."""
from __future__ import annotations

import pytest
from area_g6_ruoli_ai import pronto  # noqa: F401 - fixture automatica
from area_g6_ruoli_ai_giro import RUOLI, giro_della_grafica
from prova_marketing import app_con_indirizzo_https  # noqa: F401 - fixture automatica

pytestmark = pytest.mark.area("g6_ruoli_ai_moduli")


@pytest.mark.parametrize("modulo", ["menu", "events", "quiz", "warehouse"])
@pytest.mark.parametrize("ruolo", RUOLI)
def prova_grafica_del_modulo(nav, db, request, ruolo, modulo):
    giro_della_grafica(nav, db, request, ruolo, modulo)
