"""Pagina pubblica e anteprima di un biglietto, aperte da chi e' entrato con ognuno dei ruoli."""
from __future__ import annotations

import prova_biglietti_pubblici as originali
import pytest
from area_g7_ruoli_a import ALTRI, cantina, nav, per, ruoli  # noqa: F401 - fixture comprese
from biglietti_comuni import ELENCO, accedi, crea_biglietto, siti_finti

pytestmark = pytest.mark.area("g7_ruoli_a_contatti")
chi = ruoli(*ALTRI)


@pytest.fixture(params=["pubblica", "anteprima"])
def scheda(request, nav, db, cantina, chi):  # noqa: F811
    """Come nella prova originale, ma anche la pagina pubblica e' aperta da una persona gia' entrata."""
    slug = crea_biglietto(db, cantina)
    siti_finti(nav.page)
    accedi(nav, cantina)
    if request.param == "pubblica":
        return f"/c/{slug}", "/c/…", chi
    return f"{ELENCO}/{slug}/preview", "/app/business-cards/…/preview", chi


prova_ogni_contatto = originali.prova_ogni_contatto
prova_salva_in_rubrica = per(originali.prova_salva_in_rubrica, "cantina", *ALTRI)
prova_cambio_lingua = per(originali.prova_cambio_lingua, "cantina", *ALTRI)
