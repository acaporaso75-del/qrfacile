"""SmartCard Social di studio, collaboratore, azienda e amministratore: file, firma, copia, condivisione e collegamenti."""
from __future__ import annotations

import pytest
from area_g7_ruoli_a import ALTRI, cantina, nav, ruoli  # noqa: F401 - fixture comprese
from prova_g5_voci import prova_g5_collegamenti_della_firma  # noqa: F401 - prova rifatta per ogni ruolo
from prova_smartcard import (  # noqa: F401 - prove rifatte per ogni ruolo
    kit,
    prova_collegamenti,
    prova_copia_e_condividi,
    prova_firma_html,
    prova_kit_completo,
)

pytestmark = pytest.mark.area("g7_ruoli_a_kit")
chi = ruoli(*ALTRI)
