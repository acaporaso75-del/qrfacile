"""Pagina di accesso e «La tua area» premute con ogni stato dell'account: ultimo modulo Link, ultimo modulo Wine, email da verificare."""
from __future__ import annotations

import re

import pytest
from ambiente import BASE
from area_g7_testata import VAI, avviso_account
from passi_comuni2 import RUOLI, persona, sessioni
from playwright.sync_api import expect
from prova_link import modulo_link  # noqa: F401 - accende QR Link e la registrazione delle aziende
from sito import controlla_contenuto

pytestmark = pytest.mark.area("g8_accesso")
AREA, AZIENDA = "La tua area", "Registrati come Azienda"
PAGINE = ("/cookies", "/legal", "/privacy", "/register-interest", "/support", "/terms", "/trust", "/guide")
CRUSCOTTO, QR = "/app/dashboard", "/app/link"
VERIFICA = "/verify-email-required"


@pytest.fixture
def entrato(nav, db):
    def fai(ruolo, modulo=None, verificata=True):
        account = persona(db, ruolo)
        if ruolo == "cantina":
            db.execute("INSERT INTO wineries (owner_user_id, name, created_at) VALUES (%s,%s,1)",
                       (account["id"], f"Cantina Collegata {account['codice']}"))
        db.execute("UPDATE users SET last_module=%s WHERE id=%s", (modulo, account["id"]))
        if not verificata:
            db.execute("UPDATE users SET email_verified=0, email_verification_required=TRUE WHERE id=%s", (account["id"],))
        nav.entra(account["email"], account["parola"])
        nav.page.wait_for_url(re.compile("/(app|verify-email-required)"))
        return account
    return fai


def nella_sua_area(page, account, arrivo):
    expect(page).to_have_url(BASE + arrivo)
    expect(page.locator(".sidebarUserEmail")).to_have_text(account["email"])


def nello_schermo(page):
    page.wait_for_load_state()  # senza lo stile la larghezza non vale
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")


# L'azienda non ha vini: per lei il cruscotto non è mai la pagina di partenza.
STATI = [(ruolo, "link", QR) for ruolo in RUOLI] + [(ruolo, "wine", CRUSCOTTO) for ruolo in RUOLI if ruolo != "business"]


@pytest.mark.parametrize("ruolo, modulo, arrivo", STATI)
def prova_g8_dal_sito_all_ultimo_modulo(nav, db, entrato, ruolo, modulo, arrivo):
    # Il primo della pagina: quasi sempre in testata, che /register-interest non ha.
    page, account = nav.page, entrato(ruolo, modulo)
    for pagina in PAGINE:
        page.goto(pagina)
        with nav.controllo(pagina, AREA, f"si apre {arrivo}, l'ultimo modulo usato", ruolo, arrivo):
            page.get_by_role("link", name=AREA, exact=True).first.click()
            nella_sua_area(page, account, arrivo)
    page.goto("/guide")
    with nav.controllo("/guide", AREA, f"nel riquadro: si apre {arrivo}, l'ultimo modulo usato", ruolo, arrivo):
        page.locator("main").get_by_role("link", name=AREA, exact=True).click()
        nella_sua_area(page, account, arrivo)
    assert sessioni(db, account) == 1


@pytest.mark.parametrize("ruolo, modulo, arrivo", STATI)
def prova_g8_dall_avviso_di_accesso(nav, db, entrato, ruolo, modulo, arrivo):
    page, account = nav.page, entrato(ruolo, modulo)
    page.goto("/login")
    avviso_account(page, account["email"])
    nello_schermo(page)
    with nav.controllo("/login", VAI, f"si apre {arrivo}, l'ultimo modulo usato", ruolo, arrivo):
        page.locator("main").get_by_role("link", name=VAI, exact=True).click()
        nella_sua_area(page, account, arrivo)
    page.goto("/login")
    with nav.controllo("/login", "Assistenza", "si apre il supporto, con l'accesso ancora aperto", ruolo, "/support"):
        page.locator(".public-topbar").get_by_role("link", name="Assistenza", exact=True).click()
        expect(page).to_have_url(f"{BASE}/support")
        controlla_contenuto(page, "/support")
        assert sessioni(db, account) == 1


@pytest.mark.parametrize("ruolo", [r for r in RUOLI if r != "admin"])
def prova_g8_email_da_verificare(nav, db, entrato, ruolo):
    """All'amministratore non si chiede: per lui «La tua area» apre sempre la sua area."""
    page, account = nav.page, entrato(ruolo, verificata=False)
    dopo = CRUSCOTTO if ruolo == "cantina" else "/app/start"
    for pagina in PAGINE:
        page.goto(pagina)
        with nav.controllo(pagina, AREA, "si apre la verifica dell'email, che poi porta alla sua area", ruolo):
            page.get_by_role("link", name=AREA, exact=True).first.click()
            expect(page).to_have_url(f"{BASE}{VERIFICA}?next={dopo}")
            expect(page.get_by_role("heading", name="Verifica il tuo indirizzo email")).to_be_visible()
            expect(page.locator("main")).to_contain_text(account["email"])
    page.goto("/login")
    expect(page).to_have_url(f"{BASE}{VERIFICA}?next={dopo}")
    assert sessioni(db, account) == 1


def prova_g8_email_da_verificare_amministratore(nav, entrato):
    page, account = nav.page, entrato("admin", verificata=False)
    for pagina in ("/support", "/guide"):
        page.goto(pagina)
        expect(page.locator(f'a[href^="{VERIFICA}"]')).to_have_count(0)
        with nav.controllo(pagina, AREA, "anche con l'email da verificare si apre il Centro Moduli", "admin", "/app/start"):
            page.get_by_role("link", name=AREA, exact=True).first.click()
            nella_sua_area(page, account, "/app/start")


@pytest.mark.parametrize("ruolo", ["visitatore", *RUOLI])
def prova_g8_registrazione_aziende_dalla_testata(nav, db, entrato, ruolo):
    """Chi è entrato ritrova questa pagina dopo aver cambiato una password: la sua sessione resta aperta."""
    page = nav.page
    account = entrato(ruolo) if ruolo != "visitatore" else None
    page.goto("/login?reset=1")
    with nav.controllo("/login", AZIENDA, "in testata: si apre il modulo per creare un account aziendale", ruolo, "/register-business"):
        page.locator(".topbar-actions").get_by_role("link", name=AZIENDA, exact=True).click()
        expect(page).to_have_url(f"{BASE}/register-business")
        expect(page.get_by_role("heading", name="Crea il tuo account aziendale")).to_be_visible()
        expect(page.get_by_label("Email", exact=True)).to_be_editable()
    for nome, arrivo in (("Registrati come Cantina", "/register-winery"), ("Registrati come Studio Grafico", "/register-studio")):
        page.goto("/login?reset=1")
        with nav.controllo("/login", nome, f"in testata: si apre {arrivo}", ruolo, arrivo):
            page.locator(".topbar-actions").get_by_role("link", name=nome, exact=True).click()
            expect(page).to_have_url(BASE + arrivo)
            controlla_contenuto(page, arrivo)
    assert account is None or sessioni(db, account) == 1
