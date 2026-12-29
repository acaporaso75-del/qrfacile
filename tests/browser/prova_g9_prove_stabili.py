"""Controllo delle prove stesse: uno script lento non le fa fallire, uno script che manca davvero si'."""
from __future__ import annotations

import pytest
from ambiente import MOTORE
from biglietti_comuni import DOMINIO, biglietto_aperto, crea_biglietto, siti_finti
from playwright.sync_api import expect

pytestmark = pytest.mark.area("g9_prove_stabili")
SCRIPT = f"{DOMINIO}/static/business-card-share.js"
# Chromium e WebKit scrivono in console il file assente con parole loro; per Firefox lo annota ambiente.py.
ASSENTE = f"risposta 404: {SCRIPT}" if MOTORE == "firefox" else "status of 404"


@pytest.fixture
def pubblico(nav, db, cantina):
    siti_finti(nav.page)
    return f"{DOMINIO}/c/{crea_biglietto(db, cantina)}"


def script_lento(page):
    """Lo script resta in arrivo per mezzo secondo dopo che il titolo si vede, come su una rete lenta."""
    def rispondi(route):
        page.wait_for_function("document.querySelector('h1')")
        page.wait_for_timeout(500)
        route.fulfill(content_type="text/javascript", body="window.arrivato = true")

    page.route(SCRIPT, rispondi)


def prova_g9_script_lento(nav, pubblico):
    page = nav.page
    script_lento(page)
    page.set_content(f"<a href='{pubblico}'>Apri</a>")
    page.get_by_role("link", name="Apri").click()
    biglietto_aperto(page, pubblico)
    assert page.evaluate("window.arrivato") is True
    page.set_content("<p>Altra pagina</p>")
    expect(page.get_by_text("Altra pagina")).to_be_visible()
    assert nav.problemi == []


@pytest.mark.parametrize("guasto, segno", [
    ("assente", ASSENTE), ("errore del server", "risposta 500"), ("rete interrotta", "richiesta esterna non riuscita"),
    ("script sbagliato", "errore JavaScript"),
])
def prova_g9_un_errore_vero_resta_un_errore(nav, pubblico, guasto, segno):
    page = nav.page
    page.route(SCRIPT, {
        "assente": lambda r: r.fulfill(status=404, body=""),
        "errore del server": lambda r: r.fulfill(status=500, body=""),
        "rete interrotta": lambda r: r.abort("failed"),
        "script sbagliato": lambda r: r.fulfill(content_type="text/javascript", body="funzione_che_non_esiste()"),
    }[guasto])
    page.set_content(f"<a href='{pubblico}'>Apri</a>")
    page.get_by_role("link", name="Apri").click()
    biglietto_aperto(page, pubblico)
    page.evaluate("1")  # gli eventi della pagina arrivano prima di questa risposta
    trovati = nav.imprevisti()
    assert any(segno in p for p in trovati), trovati
    nav.problemi.clear()  # visti qui: alla chiusura farebbero fallire la prova, com'e' giusto per tutte le altre
