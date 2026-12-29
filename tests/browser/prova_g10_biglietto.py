"""Scheda del biglietto: campi e pulsanti staccati, provincia accanto a CAP e città."""
from __future__ import annotations

import pytest
from aiuti_etichette import Errori
from area_g9_aspetto_scatti import foto
from biglietti_comuni import ELENCO, accedi, biglietto, crea_biglietto

pytestmark = pytest.mark.area("g10_biglietto")


def prova_g10_scheda_del_biglietto(nav, db, cantina):
    page, slug = nav.page, crea_biglietto(db, cantina)
    accedi(nav, cantina)
    with Errori() as errori:
        foto(nav, errori, "cantina", "g10-biglietto", f"{ELENCO}/{slug}")
        with errori.voce("provincia dopo la città"):
            nomi = page.locator('input[name="postal_code"], input[name="city"], input[name="region"]').evaluate_all("l => l.map(e => e.name)")
            assert nomi == ["postal_code", "city", "region"]
        with errori.voce("codice del collaboratore staccato"):
            sopra = page.locator("[name=editor_email]").bounding_box()
            titolo = page.locator("label:has([name=editor_code])").bounding_box()
            assert titolo["y"] - sopra["y"] - sopra["height"] >= 10
        with errori.voce("pulsanti staccati"):
            aree = [b.bounding_box() for b in page.locator('form:has([name=intent]) button[name=intent]').all()]
            assert len(aree) == 3
            for a, b in zip(aree, aree[1:]):
                accanto = abs(a["y"] - b["y"]) < 2
                assert (b["x"] - a["x"] - a["width"] if accanto else b["y"] - a["y"] - a["height"]) >= 10
    with nav.controllo(f"{ELENCO}/…", "Salva bozza", "la provincia scritta accanto alla città si salva nel suo campo"):
        page.locator("input[name=region]").fill("Benevento")
        page.get_by_role("button", name="Salva bozza").click()
        page.wait_for_load_state()
        assert biglietto(db, slug)["draft"]["region"] == "Benevento"
