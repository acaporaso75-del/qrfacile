"""Home e guida con la stampa GS1 accesa, premute da chi e' gia' entrato."""
from __future__ import annotations

import prova_sito_retro
import pytest
from area_g5_ruoli_sito import chi, nav, solo  # noqa: F401 - fixture comprese
from prova_sito_retro import RETRO, app  # noqa: F401 - avvia l'app con la stampa GS1

pytestmark = pytest.mark.area("g5_ruoli_sito_retro")

prova_collegamenti = solo(prova_sito_retro.prova_collegamenti, pagina=("/", "/guide", f"{RETRO}?bevanda=liquori"))
