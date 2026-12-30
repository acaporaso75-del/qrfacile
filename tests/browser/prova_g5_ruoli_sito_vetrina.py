"""Vetrine dei moduli, demo, manuali, guide e informativa AI premuti da chi e' gia' entrato, con i moduli spenti."""
from __future__ import annotations

import prova_sito
import prova_sito_guide
import pytest
from area_g5_ruoli_sito import arrivi_da_collegato, chi, controllo_da_collegato, copia, nav, solo  # noqa: F401 - fixture comprese
from prova_ai import prova_collegamenti_dell_informativa  # noqa: F401
from prova_sito import prova_manuali_pdf  # noqa: F401

pytestmark = pytest.mark.area("g5_ruoli_sito_vetrina")

prova_collegamenti = copia(
    solo(prova_sito.prova_collegamenti, pagina=("/wine", "/link", "/events", "/demo/public-label", "/register-interest")),
    VOCI={pagina: arrivi_da_collegato(voci, pagina) for pagina, voci in prova_sito.VOCI.items()},
    controlla_contenuto=controllo_da_collegato(prova_sito.controlla_contenuto))
prova_indice = solo(prova_sito_guide.prova_indice, lingua=("it",))
prova_guida = solo(prova_sito_guide.prova_guida, lingua=("it",), modulo=("wine",))
