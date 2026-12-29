"""Menu laterale usato con la sola tastiera, per ogni ruolo: ordine, fuoco visibile, arrivo e uscita."""
from __future__ import annotations

import pytest
from ambiente import BASE
from area_g4_sito import con_tab, fermate
from passi_comuni2 import sessioni
from playwright.sync_api import expect
from prova_sito_menu import BARRA, accedi, moduli_accesi, persona  # noqa: F401 - fixture comprese
from sito import collegamenti, controlla_contenuto, nomi

pytestmark = pytest.mark.area("g4_menu")
PARTENZA = "/app/start"


def tab_prima_del_menu(page):
    """Quante volte si preme Tab, dall'inizio della pagina, prima che il fuoco entri nel menu."""
    for premuti in range(90):
        page.keyboard.press("Tab")
        if page.evaluate("!!document.activeElement.closest('.sidebar')"):
            return premuti
    raise AssertionError("il menu non si raggiunge da tastiera")


@pytest.mark.parametrize("ruolo", BARRA)
def prova_menu(nav, db, persona, ruolo):  # noqa: F811
    page, voci, account = nav.page, BARRA[ruolo], persona(ruolo)
    accedi(nav, account)
    page.goto(PARTENZA)
    trovati = nomi(page, ".sidebar")
    assert set(trovati) == set(voci)
    # Sul telefono il menu sta sotto la pagina: da tastiera prima si attraversa il contenuto, poi tutto il menu di seguito.
    prima = 1 if nav.vista == "desktop" else tab_prima_del_menu(page)
    assert (prima == 1) is (nav.vista == "desktop")
    page.goto(PARTENZA)
    raggiunti = fermate(page, prima + len(trovati) + 1)
    assert raggiunti[0] == "Vai al contenuto principale"
    assert raggiunti[prima:] == [*trovati, "Logout"]
    for indice, nome in enumerate(trovati):
        arrivo, testo = voci[nome]
        with nav.controllo(PARTENZA, nome, f"da sola tastiera: apre {arrivo}", ruolo, arrivo):
            page.goto(PARTENZA)
            con_tab(page, collegamenti(page, ".sidebar").nth(indice), prima + indice + 1)
            page.keyboard.press("Enter")
            expect(page).to_have_url(BASE + arrivo)
            expect(page.locator("main").get_by_text(testo).first).to_be_visible()
    with nav.controllo(PARTENZA, "Vai al contenuto principale", "da sola tastiera: salta tutto il menu", ruolo, "#main-content"):
        page.goto(PARTENZA)
        con_tab(page, page.locator("a.skipLink"), 1)
        page.keyboard.press("Enter")
        expect(page.locator("#main-content")).to_be_focused()
        page.keyboard.press("Tab")
        assert not page.evaluate("!!document.activeElement.closest('.sidebar')")
    if nav.vista != "desktop":
        with nav.controllo(PARTENZA, "Menu", "da sola tastiera: dalla testata si scende al menu", ruolo, "#menu"):
            page.goto(PARTENZA)
            con_tab(page, page.locator("a.menuJump"))
            page.keyboard.press("Enter")
            expect(page.locator("#menu")).to_be_focused()
            expect(page.locator("#menu .navItem").first).to_be_in_viewport()
    with nav.controllo(PARTENZA, "Logout", "da sola tastiera: sessione chiusa e pagina di accesso", ruolo):
        page.goto(PARTENZA)
        con_tab(page, page.locator(".sidebar").get_by_role("button", name="Logout", exact=True), prima + len(trovati) + 1)
        page.keyboard.press("Enter")
        expect(page).to_have_url(f"{BASE}/login")
        controlla_contenuto(page, "/login")
        assert sessioni(db, account) == 0
