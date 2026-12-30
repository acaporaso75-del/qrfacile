"""Pagina del vino: lingua attiva annunciata e indicazioni di raccolta uguali in anteprima e per il cliente. 390 px e desktop."""
from __future__ import annotations

import pytest
from aiuti_etichette import entra, prepara  # noqa: F401 - prepara e' una fixture
from ambiente import BASE
from playwright.sync_api import expect

pytestmark = pytest.mark.area("g14_lingua")
LINGUE = (("EN", "en", "Language"), ("IT", "it", "Lingua"))
RACCOLTA = "Raccolta vetro"


def raccolta(pagina) -> str:
    """Le indicazioni si vedono; restituisce il testo di tutta la parte, per confrontare le due pagine."""
    expect(pagina.locator(".recycleItem .qrfPublicRecycleCollection")).to_have_text(RACCOLTA)
    nota = pagina.locator("#qrf-public-recycle-meta")
    expect(nota).to_be_visible()
    return pagina.locator(".recycleItem").inner_text() + nota.inner_text()


def cambia_lingua(nav, page, pagina: str, indirizzo: str, ruolo: str) -> None:
    for sigla, lingua, nome in LINGUE:
        with nav.controllo(pagina, sigla, f"pagina in {lingua}, lingua attiva annunciata", ruolo):
            with page.expect_response(f"{BASE}{indirizzo}?lang={lingua}") as attesa:
                page.locator(".languageSwitch").get_by_role("link", name=sigla, exact=True).click()
            assert attesa.value.headers["content-language"] == lingua
            expect(page.locator("html")).to_have_attribute("lang", lingua)
            menu = page.get_by_role("navigation", name=nome, exact=True)
            expect(menu.locator("[aria-current=page]")).to_have_text([sigla])
            page.wait_for_load_state()  # senza lo stile la larghezza non vale
            assert page.locator("html").evaluate("e => e.scrollWidth <= e.clientWidth")


def prova_g14_anteprima_come_la_vede_il_cliente(nav, cantina, prepara):  # noqa: F811
    page, dati = nav.page, prepara("completo")
    entra(nav, cantina)
    anteprima, pubblica = f"/app/wine/{dati['w']}/preview", f"/e/{dati['slug']}"
    page.goto(f"/app/wine/{dati['w']}/review")
    with nav.controllo("/app/wine/…/review", "Mobile", "nel riquadro ci sono le indicazioni di raccolta"):
        page.get_by_role("button", name="Mobile", exact=True).click()
        raccolta(page.frame_locator("iframe"))
    page.goto(anteprima)
    cambia_lingua(nav, page, "/app/wine/…/preview", anteprima, "cantina")
    vista_dalla_cantina = raccolta(page)
    page.goto(f"/app/wine/{dati['w']}/review")
    with nav.controllo("/app/wine/…/review", "Pubblica etichetta", "il cliente legge le stesse indicazioni dell'anteprima"):
        page.get_by_role("button", name="Pubblica etichetta").first.click()
        expect(page.get_by_text("Etichetta pubblicata correttamente")).to_be_visible()
        cliente = nav.nuovo_contesto().new_page()
        cliente.goto(pubblica)
        assert raccolta(cliente) == vista_dalla_cantina
    cambia_lingua(nav, cliente, "/e/…", pubblica, "visitatore")
