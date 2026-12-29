"""Email confermata e ritorno alla propria area quando l'ultimo modulo usato e' QRFacile Link."""
from __future__ import annotations

import re

import psycopg
import pytest
from ambiente import BASE
from passi_comuni2 import RUOLI, persona, rientra, sessioni
from playwright.sync_api import expect
from prova_accesso import collegamento
from sito import controlla_contenuto

pytestmark = pytest.mark.area("g7_matrice_accesso")
AREA = "La tua area"


@pytest.fixture(scope="session", autouse=True)
def modulo_link(dsn):
    with psycopg.connect(dsn, autocommit=True) as db:
        db.execute("UPDATE module_switches SET enabled=TRUE WHERE key='link'")


@pytest.fixture(params=list(RUOLI))
def account(request, nav, db):
    """Entrato con il ruolo scelto; l'ultimo modulo usato e' Link."""
    account = persona(db, request.param)
    if request.param == "cantina":
        db.execute("INSERT INTO wineries (owner_user_id, name, created_at) VALUES (%s,%s,1)", (account["id"], f"Cantina Link {account['codice']}"))
    nav.page.goto("/login")
    rientra(nav.page, account)
    nav.page.wait_for_url(re.compile("/app/"))
    db.execute("UPDATE users SET last_module='link' WHERE id=%s", (account["id"],))
    return account


def nei_suoi_qr(page, account):
    expect(page).to_have_url(f"{BASE}/app/link")
    expect(page.locator(".topbar-titleblock")).to_contain_text("I miei QR")
    expect(page.locator(".sidebarUserEmail")).to_have_text(account["email"])


def prova_g7_dal_sito_ai_propri_qr(nav, db, account):
    page = nav.page
    page.goto("/")
    with nav.controllo("/", AREA, "ultimo modulo usato Link: si aprono i propri QR, senza rifare l'accesso", account["ruolo"]):
        page.locator(".public-topbar").get_by_role("link", name=AREA, exact=True).click()
        nei_suoi_qr(page, account)
    assert sessioni(db, account) == 1


def conferma(page, db, posta, account, quanti):
    """Chiede l'email di verifica dalla pagina e apre il link ricevuto, restando nello stesso accesso."""
    db.execute("UPDATE users SET email_verified=0, email_verification_required=TRUE WHERE id=%s", (account["id"],))
    page.goto("/verify-email-required")
    page.get_by_role("button", name="Invia di nuovo l'email").click()
    page.goto(collegamento(posta.attendi(account["email"], quanti)[-1]))
    expect(page.get_by_role("heading", level=1)).to_have_text("Email verificata")
    assert db.execute("SELECT email_verified FROM users WHERE id=%s", (account["id"],)).fetchone()["email_verified"] == 1


def prova_g7_email_confermata(nav, db, posta, account):
    page, ruolo = nav.page, account["ruolo"]
    conferma(page, db, posta, account, 1)
    with nav.controllo("/verify-email/…", "Home", "si apre la home, con l'accesso ancora aperto", ruolo):
        page.locator(".public-topbar").get_by_role("link", name="Home", exact=True).click()
        expect(page).to_have_url(f"{BASE}/")
        controlla_contenuto(page, "/")
        expect(page.locator(".public-topbar").get_by_role("link", name=AREA, exact=True)).to_be_visible()
    conferma(page, db, posta, account, 2)
    with nav.controllo("/verify-email/…", "Vai alla tua area", "ultimo modulo usato Link: si aprono i propri QR", ruolo):
        page.locator("main").get_by_role("link", name="Vai alla tua area", exact=True).click()
        nei_suoi_qr(page, account)
    assert sessioni(db, account) == 1


def registrazione_azienda(nav, indirizzo, ruolo):
    page = nav.page
    page.goto(indirizzo)
    with nav.controllo("/login", "Registrati come Azienda", "in alto: si apre il modulo per creare un account aziendale", ruolo):
        page.locator(".topbar-actions").get_by_role("link", name="Registrati come Azienda", exact=True).click()
        expect(page).to_have_url(f"{BASE}/register-business")
        expect(page.get_by_role("heading", name="Crea il tuo account aziendale")).to_be_visible()
        expect(page.get_by_label("Email", exact=True)).to_be_editable()


def prova_g7_registrazione_azienda_dalla_testata(nav):
    registrazione_azienda(nav, "/login", "visitatore")


def prova_g7_registrazione_azienda_con_un_account_aperto(nav, db, account):
    """Dopo una nuova password la pagina di accesso resta, anche se in quel browser c'e' gia' una sessione."""
    registrazione_azienda(nav, "/login?reset=1", account["ruolo"])
    assert sessioni(db, account) == 1
