"""Menu laterale, salti, uscita e cornice pubblica per studio, collaboratore e amministratore, con QR Link spento."""
from __future__ import annotations

import re

import pytest
from ambiente import BASE
from area_g7_testata import avviso_account
from passi_admin_studio import arrivato, entra, scade_la_sessione
from passi_comuni2 import ACCESSO, INTERNI, persona, sessioni, tabella_commissioni, uscita
from playwright.sync_api import expect
from sito import controlla_contenuto, premi

pytestmark = pytest.mark.area("comuni2_menu")
# Pagina con il solo «Logout» del menu laterale: la testata non ne ha un secondo.
PAGINA = "/app/new-external"


@pytest.fixture(scope="session", autouse=True)
def commissioni(dsn):
    tabella_commissioni(dsn)


@pytest.fixture(params=INTERNI)
def account(request, db):
    return persona(db, request.param)


def prova_qr_link_con_modulo_spento(nav, db, account):
    page = nav.page
    entra(nav, account)
    page.goto("/app/start")
    with nav.controllo("/app/start", "🔗 QR Link 3 gratuiti", "si apre la creazione di un QR Link", account["ruolo"], "/app/new-external"):
        page.locator(".sidebar .nav a", has_text="QR Link").click()
        expect(page).to_have_url(BASE + PAGINA)
        expect(page.get_by_role("heading", level=1)).to_have_text("QR Link")
        expect(page.get_by_text("QR link creati finora: 0")).to_be_visible()
    page.go_back()
    expect(page).to_have_url(f"{BASE}/app/start")
    scade_la_sessione(db, account)
    with nav.controllo("/app/start", "🔗 QR Link 3 gratuiti", "a sessione scaduta chiede di accedere", account["ruolo"], "/app/new-external"):
        page.locator(".sidebar .nav a", has_text="QR Link").click()
        expect(page).to_have_url(re.compile(r"/login\?next=/app/new-external"))
        expect(page.get_by_text("La sessione è scaduta. Accedi di nuovo.")).to_be_visible()


def prova_menu_del_collaboratore(nav, db):
    """Il collaboratore lavora come lo studio e ha le stesse tre voci in piu'."""
    page = nav.page
    entra(nav, persona(db, "collaboratore"))
    for elemento, testo, arrivo in (
        ("🎨 Area Studio Inviti e cantine", "Area Studio", "studio"),
        ("⚙️ Profilo Studio Dati e impostazioni", "Profilo Studio", "profilo"),
        ("💶 Bonus Maturazione e payout", "Bonus", ("/studio/commissions", "QRFACILE", "Commissioni")),
    ):
        with nav.controllo("/app/start", elemento, "apre la pagina giusta", "collaboratore"):
            page.goto("/app/start")
            page.locator(".sidebar .nav a", has_text=testo).click()
            assert arrivato(page, arrivo)


def prova_uscita_dal_menu_laterale(nav, db, account):
    page, ruolo = nav.page, account["ruolo"]
    entra(nav, account)
    page.goto(PAGINA)
    altra = page.context.new_page()
    altra.goto("/app/start")
    with nav.controllo(PAGINA, "Logout", "due clic: sessione chiusa; Indietro e l'indirizzo diretto non riaprono l'area", ruolo):
        uscita(page, ".sidebar").dblclick()
        expect(page).to_have_url(ACCESSO)
        assert sessioni(db, account) == 0
        page.go_back()
        expect(page).to_have_url(re.compile(r"/login\?next=/app/new-external"))
        page.goto("/app/billing")
        expect(page).to_have_url(re.compile(r"/login\?next=/app/billing"))
        expect(page.locator(".sidebar")).to_have_count(0)
    with nav.controllo("/app/start", "💳 Crediti Pacchetti", "da un'altra scheda rimasta aperta chiede di accedere", ruolo):
        altra.locator(".sidebar .nav a", has_text="Crediti").click()
        expect(altra).to_have_url(re.compile(r"/login\?next=/app/billing"))


def prova_uscita_con_la_sessione_scaduta(nav, db, account):
    page = nav.page
    entra(nav, account)
    page.goto(PAGINA)
    scade_la_sessione(db, account)
    with nav.controllo(PAGINA, "Logout", "a sessione già scaduta porta all'accesso senza errori", account["ruolo"]):
        uscita(page, ".sidebar").click()
        expect(page).to_have_url(ACCESSO)
        expect(page.get_by_role("button", name="Entra", exact=True)).to_be_visible()


def prova_salti_nella_pagina(nav, account):
    page, ruolo = nav.page, account["ruolo"]
    entra(nav, account)
    page.goto(PAGINA)
    with nav.controllo(PAGINA, "Vai al contenuto principale", "è il primo elemento da tastiera e porta al contenuto", ruolo):
        page.keyboard.press("Tab")
        expect(page.locator("a.skipLink")).to_be_focused()
        expect(page.locator("a.skipLink")).to_be_in_viewport()
        page.keyboard.press("Enter")
        expect(page.locator("#main-content")).to_be_focused()
    page.goto(PAGINA)
    salto, menu = page.locator("a.menuJump"), page.locator("#menu")
    if nav.vista == "desktop":
        with nav.controllo(PAGINA, "Menu", "sul computer il menu è già accanto: il salto non serve", ruolo):
            expect(salto).to_be_hidden()
            expect(menu).to_be_in_viewport()
        return
    with nav.controllo(PAGINA, "Menu", "un tocco in alto porta al menu", ruolo, "#menu"):
        # La pagina e' corta: l'inizio del menu si intravede in fondo. Dopo il tocco deve stare in cima allo schermo.
        altezza = page.viewport_size["height"]
        assert menu.bounding_box()["y"] > altezza / 2
        salto.click()
        expect(page).to_have_url(f"{BASE}{PAGINA}#menu")
        page.wait_for_function("alto => Math.abs(document.getElementById('menu').getBoundingClientRect().top) < alto", arg=altezza / 8)
        expect(menu.locator(".navItem").first).to_be_in_viewport(ratio=1)


CORNICE = {
    ".footer": {"Note legali": "/legal", "Privacy Policy": "/privacy", "Cookie Policy": "/cookies", "Termini di servizio": "/terms"},
    ".public-topbar": {"QRFACILE": "/", "Accedi": "/login", "Registrati come Cantina": "/register-winery",
                       "Registrati come Studio Grafico": "/register-studio"},
}


def prova_cornice_pubblica(nav, db, account):
    """Chi e' gia' entrato puo' seguire i link delle pagine pubbliche senza perdere la sessione."""
    page, ruolo = nav.page, account["ruolo"]
    entra(nav, account)
    for zona, voci in CORNICE.items():
        for elemento, arrivo in voci.items():
            with nav.controllo("/pricing", elemento, f"apre {arrivo}", ruolo, arrivo):
                page.goto("/pricing")
                page.locator(zona).get_by_role("link", name=elemento, exact=True).click()
                if arrivo == "/login":  # chi e' gia' entrato legge quale account e' aperto
                    avviso_account(page, account["email"])
                    continue
                expect(page).to_have_url(BASE + arrivo)
                controlla_contenuto(page, arrivo)
    with nav.controllo("/pricing", "Vai al contenuto principale", "da tastiera porta al contenuto", ruolo, "#main-content"):
        page.goto("/pricing")
        premi(page, page.locator("a.skipLink"))
        expect(page.locator("#main-content")).to_be_focused()
    page.goto("/app/start")
    expect(page.locator(".sidebarUserEmail")).to_have_text(account["email"])
    assert sessioni(db, account) == 1
