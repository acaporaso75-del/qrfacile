"""«Vai al contenuto principale» dopo aver scelto una sezione da tastiera, con ogni motore.

In WebKit su Linux, dopo un clic del mouse su un pulsante, Maiusc+Tab resta fermo su quel pulsante, anche in una pagina
senza codice dell'app. Per quel motore quest'area sostituisce g6_voci_salto: ne ripete tutte le altre prove e rifa' da
tastiera la sola che parte da un clic.
"""
from __future__ import annotations

import pytest
from aiuti_etichette import entra, prepara  # noqa: F401 - prepara e' una fixture
from ambiente import BASE, MOTORE
from playwright.sync_api import expect
from prova_g6_voci_salto import DATI_VINO, SALTO, solo_sezione

if MOTORE == "webkit":
    from prova_g6_voci_salto import (  # noqa: F401 - prove ripetute qui
        prova_ancore_delle_sezioni,
        prova_menu_dal_telefono_dopo_aver_scelto_una_sezione,
        prova_salto_al_contenuto,
    )

pytestmark = pytest.mark.area("g8_motori")


def prova_g8_salto_dopo_una_sezione_scelta_da_tastiera(nav, cantina, prepara):  # noqa: F811
    """Come la prova gemella di g6_voci_salto, ma la sezione si sceglie con le frecce: il fuoco parte dal suo pulsante."""
    page, w = nav.page, prepara("foto")["w"]
    entra(nav, cantina)
    page.goto(f"/app/wine/{w}/compliance")
    page.locator("#tab-ingredients").focus()
    for _ in range(2):
        page.keyboard.press("ArrowRight")
    expect(page.locator("#tab-recycling")).to_be_focused()
    solo_sezione(page, "recycling")
    with nav.controllo(DATI_VINO, SALTO, "da sola tastiera: il fuoco va sul contenuto e la sezione resta aperta", "cantina", "#main-content"):
        for _ in range(60):
            page.keyboard.press("Shift+Tab")
            if page.evaluate("document.activeElement.matches('a.skipLink')"):
                break
        expect(page.locator("a.skipLink")).to_be_focused()
        page.keyboard.press("Enter")
        expect(page).to_have_url(f"{BASE}/app/wine/{w}/compliance#main-content")
        expect(page.locator("main#main-content.content")).to_be_focused()
        solo_sezione(page, "recycling")
