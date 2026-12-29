"""Le nove pagine di esempio in static/scopri, premute da chi e' gia' entrato."""
from __future__ import annotations

import prova_sito_scopri
import pytest
from area_g5_ruoli_sito import arrivi_da_collegato, chi, controllo_da_collegato, copia, nav  # noqa: F401 - fixture comprese
from prova_sito_scopri import registrazione_aziende_accesa  # noqa: F401 - fixture

pytestmark = pytest.mark.area("g5_ruoli_sito_scopri")

prova_collegamenti = copia(
    prova_sito_scopri.prova_collegamenti,
    voci=lambda nome: arrivi_da_collegato(prova_sito_scopri.voci(nome)),
    controlla_contenuto=controllo_da_collegato(prova_sito_scopri.controlla_contenuto))
