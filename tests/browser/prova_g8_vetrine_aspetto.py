"""Vetrina Wine: titolo, testo ed etichette si leggono su tutto lo sfondo, dal telefono al computer."""
from __future__ import annotations

import pytest
from area_g8_contrasto import contrasti

pytestmark = pytest.mark.area("g8_vetrine_aspetto")
LARGHEZZE = {"telefono-390": (360, 390, 768), "desktop": (1024, 1100, 1280, 1920)}


def prova_g8_testo_della_vetrina_wine(nav):
    page = nav.page
    for larghezza in LARGHEZZE[nav.vista]:
        page.set_viewport_size({"width": larghezza, "height": 900})
        with nav.controllo("/wine", "aspetto della pagina", f"{larghezza} px: contrasto di almeno 4,5 in ogni riga del riquadro", "visitatore"):
            page.goto("/wine", wait_until="networkidle")
            misure = contrasti(page, ".wineHero")
            assert len(misure) >= 10
            assert [m for m in misure if m[1] < 4.5] == []
            # larghezza_in_piu confronta con la vista di partenza, che qui cambia
            page.wait_for_load_state()  # senza lo stile la larghezza non vale
            assert page.evaluate("document.documentElement.scrollWidth") <= larghezza
