"""Pagina di accesso, supporto, pagine d'errore e «La tua area» premute da chi e' gia' entrato, per i ruoli che mancavano."""
from __future__ import annotations

import pytest
from ambiente import BASE
from passi_admin_studio import entra
from passi_comuni2 import RUOLI, persona, sessioni
from playwright.sync_api import expect
from prova_link import modulo_link  # noqa: F401 - accende la registrazione delle aziende
from sito import ARRIVI, controlla_contenuto

pytestmark = pytest.mark.area("g7_ruoli_c_accesso")
# Chi e' entrato e registra un secondo account arriva qui: la pagina parla dell'account nuovo, la sua sessione resta aperta.
DOPO_LA_REGISTRAZIONE = "/login?created=1"
TESTATA, PAGINA = ".public-topbar", "main"
VOCI = [
    ("Home", TESTATA, "/"), ("Prezzi", TESTATA, "/pricing"), ("Password dimenticata?", PAGINA, "/forgot-password"),
    ("Torna alla home", PAGINA, "/"), ("Registrati come Cantina", PAGINA, "/register-winery"),
    ("Registrati come Studio Grafico", PAGINA, "/register-studio"),
    ("Registrati come Azienda o Professionista", PAGINA, "/register-business"),
]
# Con QR Link acceso la pagina dei prezzi ha un altro titolo.
ARRIVI_QUI = {**ARRIVI, "/pricing": ("Prezzi QRFacile Wine e Link | Crediti per QR dinamici", ARRIVI["/pricing"][1])}
# Un invito che non esiste risponde con la pagina d'errore comune, uguale per tutti i ruoli. /app/invite/resume ha la sua: prova_g10_accesso.py.
ERRORE = "/app/invite/winery/accept/" + "x" * 43
RICHIESTA = "/support?subject=Preventivo%20retroetichetta"
POSTA = "mailto:info@enolab.it?subject=QRFacile%20-%20Preventivo%20retroetichetta"


@pytest.fixture
def entrato(nav, db):
    def fai(ruolo: str) -> dict:
        account = persona(db, ruolo)
        if ruolo == "cantina":
            db.execute("INSERT INTO wineries (owner_user_id, name, created_at) VALUES (%s,%s,1)",
                       (account["id"], f"Cantina Collegata {account['codice']}"))
        if ruolo != "visitatore":
            entra(nav, account)
        return account
    return fai


@pytest.mark.parametrize("ruolo", list(RUOLI))
def prova_g7c_pagina_di_accesso_da_collegato(nav, db, entrato, ruolo):
    page, account = nav.page, entrato(ruolo)
    for nome, zona, arrivo in VOCI:
        page.goto(DOPO_LA_REGISTRAZIONE)
        expect(page.locator('main form[action="/login"]')).to_be_visible()
        with nav.controllo("/login", nome, f"apre {arrivo}", ruolo, arrivo):
            page.locator(zona).get_by_role("link", name=nome, exact=True).click()
            expect(page).to_have_url(BASE + arrivo)
            if arrivo == "/register-business":
                expect(page.get_by_label("Nome dell'attività o tuo nome")).to_be_visible()
            else:
                controlla_contenuto(page, arrivo, ARRIVI_QUI)
    assert sessioni(db, account) == 1


@pytest.mark.parametrize("ruolo", list(RUOLI))
def prova_g7c_email_al_supporto(nav, entrato, ruolo):
    """Non si apre nessuna posta: si controlla l'indirizzo esatto che il browser ha provato ad aprire."""
    page = nav.page
    entrato(ruolo)
    page.goto(RICHIESTA)
    nav.ammetti(f"richiesta esterna non riuscita: {POSTA}")
    with nav.controllo("/support", "info@enolab.it", f"apre {POSTA}", ruolo):
        with page.expect_event("requestfailed", lambda r: r.url == POSTA):
            page.locator("main").get_by_role("link", name="info@enolab.it", exact=True).click()
        expect(page).to_have_url(BASE + RICHIESTA)


@pytest.mark.parametrize("ruolo", ["visitatore", *(r for r in RUOLI if r != "cantina")])
def prova_g7c_dalla_pagina_di_errore(nav, db, ruolo):
    page = nav.page
    if ruolo != "visitatore":
        entra(nav, persona(db, ruolo))
    nav.ammetti("404")
    page.goto("/")
    with nav.controllo(ERRORE, "Torna indietro", "si ritrova la pagina di prima", ruolo):
        assert page.goto(ERRORE).status == 404
        expect(page.get_by_role("heading", level=1)).to_be_visible()
        expect(page.get_by_text("Invito non valido")).to_be_visible()
        page.get_by_role("link", name="Torna indietro", exact=True).click()
        expect(page).to_have_url(f"{BASE}/")
        controlla_contenuto(page, "/")
    if ruolo == "visitatore":
        return
    with nav.controllo(ERRORE, "Assistenza", "apre il supporto", ruolo):
        assert page.goto(ERRORE).status == 404
        page.get_by_role("link", name="Assistenza", exact=True).click()
        expect(page).to_have_url(f"{BASE}/support")
        controlla_contenuto(page, "/support")


@pytest.mark.parametrize("ruolo", ["studio", "collaboratore", "admin"])
def prova_g7c_dal_sito_al_cruscotto(nav, db, entrato, ruolo):
    """Chi ha lavorato per ultimo sui vini ritrova il cruscotto, come una cantina."""
    page, account = nav.page, entrato(ruolo)
    db.execute("UPDATE users SET last_module='wine' WHERE id=%s", (account["id"],))
    for pagina in ("/", "/link"):  # /wine ha «Apri QRFacile Wine»: vedi prova_g8_allinea.py
        page.goto(pagina)
        with nav.controllo(pagina, "La tua area", "ultimo modulo Wine: si apre il cruscotto", ruolo, "/app/dashboard"):
            page.locator(TESTATA).get_by_role("link", name="La tua area", exact=True).click()
            expect(page).to_have_url(f"{BASE}/app/dashboard")
            expect(page.locator(".sidebarUserEmail")).to_have_text(account["email"])
            expect(page.locator(".dashboardWrap")).to_be_visible()
