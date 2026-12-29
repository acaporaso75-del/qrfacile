"""«Vai al contenuto principale» da sola tastiera, per ogni ruolo.

Il salto e' scritto due volte: nelle pagine con il menu laterale (``main.content``), che vede solo chi e' entrato, e in
quelle pubbliche (``main.publicMain``), le sole che vede il visitatore. Ogni controllo verifica in quale delle due si trova.
"""
from __future__ import annotations

import pytest
from aiuti_etichette import entra, prepara  # noqa: F401 - prepara e' una fixture
from ambiente import BASE, percorso
from area_g4_sito import con_tab
from passi_comuni2 import da_lavoro, persona
from playwright.sync_api import expect

pytestmark = pytest.mark.area("g6_voci_salto")
SALTO = "Vai al contenuto principale"
DATI_VINO = "/app/wine/…/compliance"
SEZIONI = {"ingredients": "#ingredienti", "nutrition": "#nutrizione", "recycling": "#riciclabilita", "more": "#altre-opzioni"}
VINO = ("/app/wine/{w}", "/app/wine/{w}/compliance", "/app/wine/{w}/images", "/app/wine/{w}/review", "/app/wine/{w}/export")
PAGINE = {
    "visitatore": ("/login", "/forgot-password", "/register-winery", "/register-studio"),
    "cantina": ("/app/start", "/app/dashboard", "/app/billing", "/app/invitations", "/app/new-wine-master", *VINO),
    "studio": ("/app/start", "/studio", "/studio/settings", "/app/billing", *VINO),
    "collaboratore": ("/app/start", "/studio", "/app/billing", *VINO),
    "business": ("/app/start", "/app/billing"),
    "admin": ("/app/start", "/admin", "/admin/credits", "/admin/modules", *VINO),
}


@pytest.mark.parametrize("ruolo", PAGINE)
def prova_salto_al_contenuto(nav, db, cantina, prepara, ruolo):  # noqa: F811
    page, dati = nav.page, {}
    if ruolo in ("cantina", "studio", "collaboratore", "admin"):
        dati = prepara("foto")
    if ruolo != "visitatore":
        account = cantina if ruolo == "cantina" else persona(db, ruolo)
        if dati and ruolo != "cantina":
            da_lavoro(db, account, cantina, dati["l"])
        entra(nav, account)
    contenuto, menu = ("main#main-content.publicMain", 0) if ruolo == "visitatore" else ("main#main-content.content", 1)
    for modello in PAGINE[ruolo]:
        indirizzo = modello.format(**dati)
        pagina = percorso(indirizzo)
        with nav.controllo(pagina, SALTO, "da sola tastiera: primo elemento, si vede e porta il fuoco sul contenuto", ruolo, "#main-content"):
            page.goto(indirizzo)
            expect(page.locator("#menu.sidebar")).to_have_count(menu)
            con_tab(page, page.locator("a.skipLink"), 1)
            page.keyboard.press("Enter")
            expect(page).to_have_url(f"{BASE}{indirizzo}#main-content")
            expect(page.locator(contenuto)).to_be_focused()
            page.keyboard.press("Tab")
            assert page.evaluate("!!document.activeElement.closest('main#main-content')"), "Tab esce dal contenuto"
        assert nav.clic[-1]["pagina"] == pagina and nav.clic[-1]["ancora"] == "main-content"


def solo_sezione(page, chiave):
    """Resta scelta e visibile questa sezione dei dati, e nessun'altra."""
    for altra, riquadro in SEZIONI.items():
        expect(page.locator(f"#tab-{altra}")).to_have_attribute("aria-selected", str(altra == chiave).lower())
        expect(page.locator(riquadro)).to_be_visible(visible=altra == chiave)


def prova_salto_dopo_aver_scelto_una_sezione(nav, cantina, prepara):  # noqa: F811
    """Dalla terza sezione dei dati si torna al salto con Maiusc+Tab: la sezione resta aperta."""
    page, w = nav.page, prepara("foto")["w"]
    entra(nav, cantina)
    page.goto(f"/app/wine/{w}/compliance")
    page.locator("#tab-recycling").click()
    solo_sezione(page, "recycling")
    with nav.controllo(DATI_VINO, SALTO, "il fuoco va sul contenuto e la sezione scelta resta aperta", "cantina", "#main-content"):
        for _ in range(60):
            page.keyboard.press("Shift+Tab")
            if page.evaluate("document.activeElement.matches('a.skipLink')"):
                break
        expect(page.locator("a.skipLink")).to_be_focused()
        page.keyboard.press("Enter")
        expect(page).to_have_url(f"{BASE}/app/wine/{w}/compliance#main-content")
        expect(page.locator("main#main-content.content")).to_be_focused()
        solo_sezione(page, "recycling")


def prova_menu_dal_telefono_dopo_aver_scelto_una_sezione(nav, cantina, prepara):  # noqa: F811
    """Anche «Menu», che c'e' solo sul telefono, e' un'ancora che non e' una sezione."""
    page, w = nav.page, prepara("foto")["w"]
    entra(nav, cantina)
    page.goto(f"/app/wine/{w}/compliance")
    page.locator("#tab-recycling").click()
    solo_sezione(page, "recycling")
    salto = page.locator("a.menuJump")
    if nav.vista == "desktop":
        expect(salto).to_be_hidden()
        return
    with nav.controllo(DATI_VINO, "Menu", "si arriva al menu e la sezione scelta resta aperta", "cantina", "#menu"):
        salto.click()
        expect(page).to_have_url(f"{BASE}/app/wine/{w}/compliance#menu")
        solo_sezione(page, "recycling")
        page.wait_for_timeout(800)  # lo scorrimento della pagina e' graduale: si guarda dove si ferma
        expect(page.locator("#menu .navItem").first).to_be_in_viewport()


def prova_ancore_delle_sezioni(nav, cantina, prepara):  # noqa: F811
    """Un'ancora di sezione apre la sua, Indietro torna alla precedente e senza ancora si apre la prima."""
    page, dati = nav.page, prepara("foto")
    indirizzo = f"/app/wine/{dati['w']}/compliance"
    entra(nav, cantina)
    with nav.controllo(DATI_VINO, "ancore delle sezioni", "ogni ancora apre la sua sezione, anche con Indietro"):
        page.goto(indirizzo)
        solo_sezione(page, "ingredients")
        for chiave in ("nutrition", "more"):
            page.evaluate("ancora => { location.hash = ancora; }", SEZIONI[chiave])
            solo_sezione(page, chiave)
        page.go_back()
        solo_sezione(page, "nutrition")
        page.go_back()
        expect(page).to_have_url(BASE + indirizzo)
        solo_sezione(page, "ingredients")
    for ancora, chiave in (("#riciclabilita", "recycling"), ("#main-content", "ingredients")):
        with nav.controllo(DATI_VINO, f"pagina aperta con {ancora}", f"si apre la sezione {chiave}"):
            page.goto("/app/start")
            page.goto(indirizzo + ancora)
            solo_sezione(page, chiave)
