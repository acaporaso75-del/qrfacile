"""Menu laterale: nessuna voce doppia, ordine da tastiera uguale a quello che si vede, «Nuovo…» solo a chi può creare."""
from __future__ import annotations

import pytest
from aiuti_etichette import collega
from ambiente import BASE
from area_g4_sito import con_tab
from passi_admin_studio import arrivato, entra
from passi_comuni2 import persona
from playwright.sync_api import expect

pytestmark = pytest.mark.area("g5_menu")
PARTENZA = "/app/start"
SALTO = "Vai al contenuto principale"
DOVE = """() => { const e = document.activeElement;
  return e.closest('#menu') ? 'menu' : e.closest('#main-content') ? 'contenuto' : e.matches('.skipLink') ? 'salto' : 'altro'; }"""
CREARE = {"/app/new-wine-master": ("🍷 Nuova etichetta Prodotto", "Nuova etichetta"),
          "/app/new-wine": ("🍾 Nuovo lotto Usa 1 QR vino", "Nuovo lotto")}


def zone(page):
    """Zone attraversate premendo solo Tab dall'inizio alla fine della pagina, senza ripetizioni vicine."""
    attraversate = []
    for _ in range(90):
        page.keyboard.press("Tab")
        dove = page.evaluate(DOVE)
        if attraversate and dove in ("altro", "salto"):
            break
        if attraversate[-1:] != [dove]:
            attraversate.append(dove)
    return attraversate


def prova_azienda_senza_voci_doppie(nav, db):
    page = nav.page
    entra(nav, persona(db, "business"))
    page.goto("/app/billing")
    with nav.controllo("/app/billing", "🧭 I miei moduli Scegli o attiva un modulo",
                       "con QR Link spento è l'unica voce che apre il Centro moduli", "business", PARTENZA):
        verso = page.locator(f'.sidebar .navItem[href="{PARTENZA}"]')
        expect(verso).to_have_count(1)
        verso.click()
        assert arrivato(page, "menu")


@pytest.mark.parametrize("ruolo", ["cantina", "studio", "business"])
def prova_ordine_da_tastiera(nav, db, cantina, ruolo):
    page = nav.page
    entra(nav, cantina if ruolo == "cantina" else persona(db, ruolo))
    page.goto(PARTENZA)
    atteso = ["salto", "menu", "contenuto"] if nav.vista == "desktop" else ["salto", "contenuto", "menu"]
    assert zone(page) == atteso, "ordine da tastiera diverso da quello che si vede"
    with nav.controllo(PARTENZA, SALTO, "primo da tastiera, si vede e sposta il fuoco sul contenuto", ruolo, "#main-content"):
        page.goto(PARTENZA)
        con_tab(page, page.locator("a.skipLink"), 1)
        page.keyboard.press("Enter")
        expect(page.locator("#main-content")).to_be_focused()
        page.keyboard.press("Tab")
        assert page.evaluate(DOVE) == "contenuto"
    if nav.vista == "desktop":
        return
    with nav.controllo(PARTENZA, "Menu", "il salto porta al menu e da lì Tab passa alla sua prima voce", ruolo, "#menu"):
        page.goto(PARTENZA)
        con_tab(page, page.locator("a.menuJump"), 2)
        page.keyboard.press("Enter")
        expect(page.locator("#menu")).to_be_focused()
        con_tab(page, page.locator("#menu a").first, 1)


def prova_schermo_che_cambia_larghezza(nav, cantina):
    """Girando il telefono o stringendo la finestra l'ordine segue quello che si vede e il fuoco non si perde."""
    page, misura = nav.page, nav.page.viewport_size
    entra(nav, cantina)
    page.goto(PARTENZA)
    voce = page.locator('#menu .navItem[href="/app/billing"]')
    with nav.controllo(PARTENZA, "larghezza dello schermo", "il menu resta uno solo, nell'ordine giusto e col fuoco dov'era"):
        voce.focus()
        for larghezza, primo in ((1366, "menu"), (390, "main-content"), (1366, "menu")):
            page.set_viewport_size({"width": larghezza, "height": misura["height"]})
            page.wait_for_function("id => document.querySelector('.shell').firstElementChild.id === id", arg=primo)
            expect(page.locator("#menu")).to_have_count(1)
            expect(voce).to_be_focused()


@pytest.mark.parametrize("ruolo", ["studio", "collaboratore"])
def prova_voci_per_creare(nav, db, cantina, ruolo):
    page, account = nav.page, persona(db, ruolo)
    collega(db, cantina, account)
    entra(nav, account)
    for href, (nome, _) in CREARE.items():
        with nav.controllo(PARTENZA, nome, "assente per chi non può creare in nessuna cantina", ruolo, href):
            page.goto(PARTENZA)
            expect(page.locator('.sidebar .navItem[href="/app/dashboard"]')).to_have_count(1)
            expect(page.locator(f'.sidebar .navItem[href="{href}"]')).to_have_count(0)
    db.execute("UPDATE studio_clients SET can_create=TRUE WHERE studio_user_id=%s", (account["id"],))
    for href, (nome, titolo) in CREARE.items():
        with nav.controllo(PARTENZA, nome, f"con il permesso di creare apre {href}", ruolo, href):
            page.goto(PARTENZA)
            page.locator(f'.sidebar .navItem[href="{href}"]').click()
            expect(page).to_have_url(BASE + href)
            expect(page.locator("main").get_by_text(titolo).first).to_be_visible()
            expect(page.get_by_text("Nessuna cantina disponibile")).to_have_count(0)
