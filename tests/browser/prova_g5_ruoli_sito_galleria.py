"""Galleria degli otto moduli nella home, premuta da chi e' gia' entrato."""
from __future__ import annotations

import pytest
from area_g5_ruoli_sito import chi, nav  # noqa: F401 - fixture comprese
from prova_g4_galleria import moduli_accesi, prova_collegamenti  # noqa: F401 - fixture compresa

pytestmark = pytest.mark.area("g5_ruoli_sito_galleria")
