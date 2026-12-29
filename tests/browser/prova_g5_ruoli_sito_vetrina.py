"""Vetrine dei moduli, demo, manuali, guide e informativa AI premuti da chi e' gia' entrato, con i moduli spenti."""
from __future__ import annotations

import prova_sito
import prova_sito_guide
import pytest
from area_g5_ruoli_sito import chi, nav, solo  # noqa: F401 - fixture comprese
from prova_ai import prova_collegamenti_dell_informativa  # noqa: F401
from prova_sito import prova_manuali_pdf  # noqa: F401

pytestmark = pytest.mark.area("g5_ruoli_sito_vetrina")

prova_collegamenti = solo(prova_sito.prova_collegamenti, pagina=("/wine", "/link", "/events", "/demo/public-label", "/register-interest"))
prova_indice = solo(prova_sito_guide.prova_indice, lingua=("it",))
prova_guida = solo(prova_sito_guide.prova_guida, lingua=("it",), modulo=("wine",))
