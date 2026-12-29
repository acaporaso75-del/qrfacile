"""Inviti di un evento e anteprima di un quiz cambiato, per studio, collaboratore, azienda e amministratore."""
from __future__ import annotations

import pytest
from area_g7_ruoli_a import ALTRI, cantina, nav, ruoli  # noqa: F401 - fixture comprese
from prova_moduli_dettagli import (  # noqa: F401 - prove rifatte per ogni ruolo
    evento_con_inviti,
    moduli_accesi,
    prova_inviti_e_conferme,
    prova_quiz_dalla_scheda_alla_risposta,
)

pytestmark = pytest.mark.area("g7_ruoli_a_dettagli")
chi = ruoli(*ALTRI)
