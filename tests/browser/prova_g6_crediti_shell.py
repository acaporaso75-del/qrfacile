"""Menu e testata di ogni ruolo con QR Link spento: nessuna voce porta a una pagina rotta o rifiutata, il fuoco si vede."""
from __future__ import annotations

from urllib.parse import urljoin, urlsplit

import pytest
from ambiente import BASE
from area_g4_sito import FUOCO_VISIBILE
from passi_admin_studio import entra
from passi_comuni2 import RUOLI, persona, tabella_commissioni
from playwright.sync_api import expect

pytestmark = pytest.mark.area("g6_crediti_shell")
PARTENZA, CREDITI = "/app/start", "/app/billing"
VOCE = "💳 Crediti Saldo, ordini e movimenti"
CORNICE = ":is(.app-topbar, #menu) :is(a[href], button)"
FUORI = """els => els.filter(e => e.offsetParent && (e.getBoundingClientRect().right > innerWidth + 1
                                  || e.getBoundingClientRect().left < -1)).map(e => e.innerText.trim())"""


@pytest.fixture(scope="session", autouse=True)
def tabelle(dsn):
    tabella_commissioni(dsn)


def prova_crediti_dell_azienda(nav, db):
    page = nav.page
    entra(nav, persona(db, "business"))
    page.goto(PARTENZA)
    with nav.controllo(PARTENZA, VOCE, "con QR Link spento apre saldo, ordini e movimenti", "business", CREDITI):
        voce = page.locator(f'#menu .navItem[href="{CREDITI}"]')
        expect(voce.locator("small")).to_have_text("Saldo, ordini e movimenti")
        voce.click()
        expect(page).to_have_url(BASE + CREDITI)
        main = page.locator("main")
        expect(main.locator(".billingGeneric b")).to_have_text("0")
        for titolo in ("Ordini", "Movimenti crediti"):
            expect(main.locator(".h2").get_by_text(titolo, exact=True)).to_be_visible()


@pytest.mark.parametrize("ruolo", RUOLI)
def prova_menu_e_testata(nav, db, cantina, ruolo):
    """Apre ogni pagina del menu e segue ogni collegamento di menu e testata."""
    page = nav.page
    entra(nav, cantina if ruolo == "cantina" else persona(db, ruolo))
    page.goto(PARTENZA)
    pagine = page.locator("#menu .navItem").evaluate_all("els => els.map(e => e.getAttribute('href'))")
    assert len(pagine) == len(set(pagine)) >= 3
    visti, rifiutati, larghi, senza_fuoco = set(), [], [], []
    with nav.controllo("pagine del menu", "menu e testata", "ogni collegamento si apre, sta nello schermo e mostra il fuoco", ruolo):
        for pagina in pagine:
            risposta = page.goto(pagina)
            if risposta.status != 200 or page.locator("#menu").count() != 1:
                rifiutati.append(f"{risposta.status} {pagina} (dal menu)")
                continue
            cornice = page.locator(CORNICE)
            larghi += [f"{pagina}: {nome}" for nome in cornice.evaluate_all(FUORI)]
            for valore in cornice.evaluate_all("els => els.filter(e => e.matches('a')).map(e => e.getAttribute('href'))"):
                url = urlsplit(urljoin(page.url, valore))
                arrivo = url.path + (f"?{url.query}" if url.query else "")
                if f"{url.scheme}://{url.netloc}" != BASE or arrivo in visti:
                    continue
                visti.add(arrivo)
                risposta = page.request.get(arrivo)
                if risposta.status != 200 or urlsplit(risposta.url).path == "/login":
                    rifiutati.append(f"{risposta.status} {arrivo} (da {pagina})")
            # Sul telefono il menu viene dopo tutta la pagina: lì l'ordine è già provato da g4_menu e g5_menu.
            zona = page.locator(CORNICE if nav.vista == "desktop" else ".app-topbar :is(a[href], button)")
            for elemento in zona.all():
                if not elemento.is_visible():
                    continue
                for _ in range(3):
                    if elemento.evaluate("e => e === document.activeElement"):
                        break
                    page.keyboard.press("Tab")
                if not elemento.evaluate(f"e => e === document.activeElement && ({FUOCO_VISIBILE})(e)"):
                    senza_fuoco.append(f"{pagina}: {elemento.inner_text()}")
        assert (rifiutati, larghi, senza_fuoco) == ([], [], [])
