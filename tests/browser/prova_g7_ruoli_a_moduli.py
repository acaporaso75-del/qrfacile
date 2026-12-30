"""Menù, Quiz, Eventi e Magazzino di un'azienda: dalla prima bozza al QR letto dal telefono, giacenza compresa."""
from __future__ import annotations

import pytest
from area_g7_ruoli_a import cantina, nav, ruoli  # noqa: F401 - fixture comprese
from prova_moduli_comuni import (  # noqa: F401 - prove rifatte dall'azienda
    modulo,
    moduli_accesi,
    prova_dalla_prima_bozza_all_anteprima,
    prova_dalla_pubblicazione_alla_scansione,
)
from prova_moduli_dettagli import prova_magazzino_giacenza  # noqa: F401 - prova rifatta dall'azienda

pytestmark = pytest.mark.area("g7_ruoli_a_moduli")
chi = ruoli("business")
