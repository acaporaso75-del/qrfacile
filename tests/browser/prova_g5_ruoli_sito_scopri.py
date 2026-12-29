"""Le nove pagine di esempio in static/scopri, premute da chi e' gia' entrato."""
from __future__ import annotations

import pytest
from area_g5_ruoli_sito import chi, nav  # noqa: F401 - fixture comprese
from prova_sito_scopri import prova_collegamenti, registrazione_aziende_accesa  # noqa: F401 - fixture compresa

pytestmark = pytest.mark.area("g5_ruoli_sito_scopri")
