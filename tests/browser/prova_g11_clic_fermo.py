"""Dati obbligatori: il riquadro in alto che arriva dopo non sposta il pulsante mentre lo si preme."""
from __future__ import annotations

import re

import pytest
from playwright.sync_api import expect
from prova_primo_qr import _due_ingredienti, _ingredienti

pytestmark = pytest.mark.area("g11_clic_fermo")


def prova_g11_il_pulsante_resta_sotto_il_dito(nav, db, cantina, bozza):
    page, ferme = nav.page, []
    _due_ingredienti(nav, cantina, bozza)
    # La risposta del controllo dei dati si tiene ferma: arriva fra la pressione e il rilascio del pulsante.
    page.route(f"**/api/wines/{bozza}/compliance-report", ferme.append)
    page.goto(f"/app/wine/{bozza}/compliance")
    riquadro = page.locator("#qrf-score-widget")
    expect(riquadro).to_contain_text("Controllo in corso…")
    altezza = riquadro.bounding_box()["height"]
    with nav.controllo("/app/wine/…/compliance", "Rimuovi", "il riquadro cambia mentre si preme: si toglie lo stesso l'ingrediente scelto"):
        pulsante = page.get_by_role("button", name="Rimuovi Anidride solforosa")
        pulsante.scroll_into_view_if_needed()
        prima = pulsante.bounding_box()
        page.mouse.move(prima["x"] + prima["width"] / 2, prima["y"] + prima["height"] / 2)
        page.mouse.down()
        assert len(ferme) == 1
        ferme[0].continue_()
        expect(riquadro).to_contain_text("Mancano 3 dati obbligatori")
        dopo, altezza_dopo = pulsante.bounding_box(), riquadro.bounding_box()["height"]
        page.mouse.up()
        assert abs(dopo["y"] - prima["y"]) < 2, f"il pulsante si sposta di {dopo['y'] - prima['y']:.0f} px sotto il dito"
        assert abs(altezza_dopo - altezza) < 1, f"il riquadro passa da {altezza:.0f} a {altezza_dopo:.0f} px"
        expect(page.get_by_text("Ingrediente rimosso")).to_be_visible()
        assert _ingredienti(db, bozza) == ["Uva"]


@pytest.mark.parametrize("da,a", ((390, 844), (844, 390)))
@pytest.mark.parametrize("vista", ("telefono-390",))
def prova_g11_telefono_girato(nav, cantina, bozza, da, a):
    """Girato mentre si aspetta: lo spazio si rifa' per la nuova larghezza. Girato dopo: niente spazio vuoto rimasto."""
    page, ferme = nav.page, []
    nav.entra(cantina["email"], cantina["parola"])
    expect(page).to_have_url(re.compile("/app/dashboard"))
    page.set_viewport_size({"width": da, "height": 1234 - da})
    page.route(f"**/api/wines/{bozza}/compliance-report", ferme.append)
    page.goto(f"/app/wine/{bozza}/compliance")
    riquadro = page.locator("#qrf-score-widget")
    alto = "e => e.getBoundingClientRect().height"
    expect(riquadro).to_contain_text("Controllo in corso…")
    minima = riquadro.evaluate("e => e.style.minHeight")
    with nav.controllo("/app/wine/…/compliance", "telefono girato", f"da {da} a {a} px: la risposta non allunga il riquadro"):
        page.set_viewport_size({"width": a, "height": 1234 - a})
        expect(riquadro).not_to_have_attribute("style", f"min-height: {minima};")
        expect(riquadro).to_contain_text("Controllo in corso…")
        prima = riquadro.evaluate(alto)
        ferme[0].continue_()
        expect(riquadro).to_contain_text("Mancano 4 dati obbligatori")
        assert abs(riquadro.evaluate(alto) - prima) < 1
    with nav.controllo("/app/wine/…/compliance", "telefono girato", f"di nuovo a {da} px dopo la risposta: nessuno spazio vuoto"):
        page.set_viewport_size({"width": da, "height": 1234 - da})
        page.wait_for_function("e => e.style.minHeight === ''", arg=riquadro.element_handle())
        expect(riquadro).to_contain_text("Mancano 4 dati obbligatori")
