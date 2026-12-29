"""Home, QR Link e prezzi con i moduli accesi, premuti da chi e' gia' entrato."""
from __future__ import annotations

import prova_sito_accesi
import pytest
from area_g5_ruoli_sito import arrivi_da_collegato, chi, controllo_da_collegato, copia, nav  # noqa: F401 - fixture comprese
from prova_sito_accesi import moduli_accesi  # noqa: F401 - fixture

pytestmark = pytest.mark.area("g5_ruoli_sito_accesi")

prova_collegamenti = copia(
    prova_sito_accesi.prova_collegamenti,
    VOCI={pagina: arrivi_da_collegato(voci, pagina) for pagina, voci in prova_sito_accesi.VOCI.items()},
    controlla=controllo_da_collegato(prova_sito_accesi.controlla))
