"""SmartCard Social di studio, collaboratore, azienda e amministratore: stili, formati e foto con QR."""
from __future__ import annotations

import pytest
from area_g7_ruoli_a import ALTRI, cantina, nav, ruoli  # noqa: F401 - fixture comprese
from prova_smartcard import kit, prova_formati, prova_foto_con_qr, prova_stili  # noqa: F401 - prove rifatte per ogni ruolo

pytestmark = pytest.mark.area("g7_ruoli_a_smartcard")
chi = ruoli(*ALTRI)
