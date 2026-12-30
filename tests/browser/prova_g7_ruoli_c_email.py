"""Verifica dell'indirizzo email premuta dai ruoli che mancavano: nuovo invio, assistenza, uscita e ritorno alla propria area.

L'amministratore non e' obbligato a verificare l'email per lavorare, ma la pagina di verifica gli si apre lo stesso.
"""
from __future__ import annotations

import re

import pytest
from ambiente import BASE
from passi_admin_studio import entra
from passi_comuni2 import persona, sessioni
from playwright.sync_api import expect
from prova_accesso import collegamento
from sito import controlla_contenuto
from strumenti import pulsante_uscita

pytestmark = pytest.mark.area("g7_ruoli_c_email")
VERIFICA, RINVIA = "/verify-email-required", "Invia di nuovo l'email"


def da_verificare(db, ruolo):
    account = persona(db, ruolo)
    db.execute("UPDATE users SET email_verified=0, email_verification_required=TRUE WHERE id=%s", (account["id"],))
    return account


def apri_la_verifica(page):
    page.goto(VERIFICA)
    expect(page.get_by_role("heading", name="Verifica il tuo indirizzo email")).to_be_visible()


def nuova_email(page, posta, account):
    apri_la_verifica(page)
    page.get_by_role("button", name=RINVIA, exact=True).click()
    return collegamento(posta.attendi(account["email"])[0])


@pytest.mark.parametrize("ruolo", ["studio", "collaboratore", "business", "admin"])
def prova_g7c_invia_di_nuovo(nav, db, posta, ruolo):
    page, account = nav.page, da_verificare(db, ruolo)
    entra_da_verificare(nav, account)
    apri_la_verifica(page)
    with nav.controllo(VERIFICA, RINVIA, "un messaggio all'indirizzo giusto e conferma a schermo", ruolo):
        page.get_by_role("button", name=RINVIA, exact=True).click()
        expect(page.get_by_text("Email di verifica inviata")).to_be_visible()
        messaggio, = posta.attendi(account["email"])
        collegamento(messaggio)
        assert db.execute("SELECT email_verified FROM users WHERE id=%s", (account["id"],)).fetchone()["email_verified"] == 0


def entra_da_verificare(nav, account):
    nav.entra(account["email"], account["parola"])
    nav.page.wait_for_url(re.compile("/(app|admin|verify-email-required)"))


@pytest.mark.parametrize("ruolo", ["collaboratore", "admin"])
def prova_g7c_assistenza_e_uscita(nav, db, ruolo):
    page, account = nav.page, da_verificare(db, ruolo)
    entra_da_verificare(nav, account)
    apri_la_verifica(page)
    with nav.controllo(VERIFICA, "Assistenza", "apre il supporto", ruolo):
        page.locator(".public-topbar").get_by_role("link", name="Assistenza", exact=True).click()
        expect(page).to_have_url(f"{BASE}/support")
        controlla_contenuto(page, "/support")
    apri_la_verifica(page)
    with nav.controllo(VERIFICA, "Esci", "sessione cancellata e si arriva all'accesso", ruolo):
        pulsante_uscita(page, "Esci", "main").click()
        expect(page).to_have_url(f"{BASE}/login")
        controlla_contenuto(page, "/login")
        assert sessioni(db, account) == 0


@pytest.mark.parametrize("ruolo", ["studio", "collaboratore", "admin"])
def prova_g7c_vai_alla_tua_area(nav, db, posta, ruolo):
    page, account = nav.page, da_verificare(db, ruolo)
    db.execute("UPDATE users SET last_module='wine' WHERE id=%s", (account["id"],))
    entra_da_verificare(nav, account)
    page.goto(nuova_email(page, posta, account))
    with nav.controllo("/verify-email/…", "Vai alla tua area", "email confermata: si apre il cruscotto, l'ultimo modulo usato", ruolo, "/app/dashboard"):
        expect(page.get_by_role("heading", level=1)).to_have_text("Email verificata")
        page.locator("main").get_by_role("link", name="Vai alla tua area", exact=True).click()
        expect(page).to_have_url(f"{BASE}/app/dashboard")
        expect(page.locator(".sidebarUserEmail")).to_have_text(account["email"])
        assert db.execute("SELECT email_verified FROM users WHERE id=%s", (account["id"],)).fetchone()["email_verified"] == 1


@pytest.mark.parametrize("ruolo", ["cantina", "studio", "collaboratore", "admin"])
def prova_g7c_esci_e_accedi(nav, db, posta, ruolo):
    """Il messaggio di un altro account viene aperto dove e' collegata la persona di questo ruolo, che esce."""
    page, account, altro = nav.page, persona(db, ruolo), da_verificare(db, "business")
    entra_da_verificare(nav, altro)
    link = nuova_email(page, posta, altro)
    entra(nav, account)
    page.goto(link)
    with nav.controllo("/verify-email/…", "Esci e accedi", "sessione cancellata e si arriva all'accesso", ruolo):
        expect(page.locator("main")).to_contain_text(account["email"])
        pulsante_uscita(page, "Esci e accedi", "main").click()
        expect(page).to_have_url(f"{BASE}/login")
        controlla_contenuto(page, "/login")
        assert sessioni(db, account) == 0
