"""Chi e' gia' entrato apre il sito pubblico o la pagina di accesso: va alla sua area, senza rifare l'accesso."""
from __future__ import annotations

import re

import pytest
from ambiente import BASE
from area_g7_testata import avviso_account
from passi_admin_studio import scade_la_sessione
from passi_comuni2 import RUOLI, persona, rientra, sessioni
from playwright.sync_api import expect
from prova_accesso import collegamento
from sito import controlla_contenuto
from strumenti import pulsante_uscita

pytestmark = pytest.mark.area("g6_sito_accesso")
AREA = "La tua area"
VETRINE = ("/", "/link", "/menu")  # /wine ha «Apri QRFacile Wine» per tutti: vedi prova_g8_allinea.py


@pytest.fixture(params=list(RUOLI))
def account(request, db):
    account = persona(db, request.param)
    if request.param == "cantina":
        db.execute("INSERT INTO wineries (owner_user_id, name, created_at) VALUES (%s,%s,1)",
                   (account["id"], f"Cantina Collegata {account['codice']}"))
    return account


def entra(nav, account):
    """Accesso dal modulo, in una finestra senza sessioni aperte."""
    nav.page.set_default_timeout(8_000)
    nav.page.goto("/login")
    rientra(nav.page, account)
    nella_sua_area(nav.page, account)


def nella_sua_area(page, account):
    expect(page).to_have_url(BASE + ("/app/dashboard" if account["ruolo"] == "cantina" else "/app/start"))
    expect(page.locator(".sidebarUserEmail")).to_have_text(account["email"])


def in_testata(page, nome):
    return page.locator(".public-topbar").get_by_role("link", name=nome, exact=True)


def prova_dal_sito_alla_propria_area(nav, db, account):
    page, ruolo = nav.page, account["ruolo"]
    entra(nav, account)
    for pagina in VETRINE:
        with nav.controllo(pagina, AREA, "in testata al posto di «Accedi»: apre l'area di chi e' entrato", ruolo):
            risposta = page.goto(pagina)
            assert "no-store" in risposta.headers["cache-control"]
            expect(page.locator('a[href="/login"]')).to_have_count(0)
            in_testata(page, AREA).click()
            nella_sua_area(page, account)
    assert sessioni(db, account) == 1


def prova_pagina_di_accesso_gia_entrati(nav, db, account):
    page, ruolo = nav.page, account["ruolo"]
    entra(nav, account)
    for indirizzo in ("/login", "/login?expired=1", "/login?next=https://altrove.example.test/", "/login?next=/login"):
        with nav.controllo("/login", "indirizzo diretto", f"{indirizzo}: dice quale account e' aperto, senza il modulo", ruolo):
            page.goto(indirizzo)
            avviso_account(page, account["email"])
    with nav.controllo("/login", "pagina chiesta", "si apre la pagina interna chiesta", ruolo):
        page.goto("/login?next=/app/billing")
        expect(page).to_have_url(f"{BASE}/app/billing")
    with nav.controllo("/login", "tasto Indietro", "si torna alla pagina di prima, senza girare in tondo", ruolo):
        page.goto("/pricing")
        page.goto("/login")
        avviso_account(page, account["email"])
        page.go_back()
        expect(page).to_have_url(f"{BASE}/pricing")
    assert sessioni(db, account) == 1


def prova_uscita_e_cambio_account(nav, db, account):
    page, ruolo, altro = nav.page, account["ruolo"], persona(db, "studio")
    entra(nav, account)
    with nav.controllo("/logout", "Esci dall’account", "sessione chiusa: tornano il modulo e «Accedi»", ruolo):
        page.goto("/logout")
        pulsante_uscita(page, "Esci dall’account").click()
        expect(page).to_have_url(f"{BASE}/login")
        controlla_contenuto(page, "/login")
        assert sessioni(db, account) == 0
    with nav.controllo("/", "Accedi", "dopo l'uscita la home propone l'accesso e si entra con un altro account", "visitatore"):
        page.goto("/")
        expect(in_testata(page, AREA)).to_have_count(0)
        in_testata(page, "Accedi").click()
        expect(page).to_have_url(f"{BASE}/login")
        rientra(page, altro)
        nella_sua_area(page, altro)


def prova_sessione_scaduta(nav, db, account):
    page, ruolo = nav.page, account["ruolo"]
    entra(nav, account)
    page.goto("/")
    scade_la_sessione(db, account)
    with nav.controllo("/", AREA, "sessione scaduta a pagina aperta: chiede di entrare e poi porta alla sua area", ruolo):
        in_testata(page, AREA).click()
        expect(page).to_have_url(re.compile(r"/login\?next=/app/(dashboard|start)&expired=1$"))
        expect(page.get_by_text("La sessione è scaduta. Accedi di nuovo.")).to_be_visible()
        rientra(page, account)
        nella_sua_area(page, account)


def prova_visitatore(nav):
    page = nav.page
    for pagina in VETRINE:
        with nav.controllo(pagina, "Accedi", "il visitatore vede «Accedi» e trova il modulo", "visitatore"):
            page.goto(pagina)
            expect(page.get_by_role("link", name=AREA, exact=True)).to_have_count(0)
            in_testata(page, "Accedi").click()
            expect(page).to_have_url(f"{BASE}/login")
            controlla_contenuto(page, "/login")


@pytest.mark.parametrize("ruolo", ["cantina", "studio", "collaboratore", "business"])
def prova_email_da_verificare_e_verificata(nav, db, posta, ruolo):
    page, account = nav.page, persona(db, ruolo)
    db.execute("UPDATE users SET email_verified=0, email_verification_required=TRUE WHERE id=%s", (account["id"],))
    page.goto("/login")
    rientra(page, account)
    page.wait_for_url(re.compile("/verify-email-required"))
    with nav.controllo("/", AREA, "email da verificare: porta alla verifica, come la pagina di accesso", ruolo):
        page.goto("/")
        in_testata(page, AREA).click()
        expect(page).to_have_url(re.compile(r"/verify-email-required\?next=/app/"))
        page.goto("/login")
        expect(page).to_have_url(re.compile(r"/verify-email-required\?next=/app/"))
        expect(page.get_by_text(account["email"])).to_be_visible()
    page.get_by_role("button", name="Invia di nuovo l'email").click()
    link, altro = collegamento(posta.attendi(account["email"])[0]), persona(db, "studio")
    if ruolo == "business":  # il messaggio viene aperto dove e' collegata un'altra persona
        page = nav.nuovo_contesto().new_page()
        page.goto("/login")
        rientra(page, altro)
        nella_sua_area(page, altro)
        with nav.controllo("/verify-email/…", "Esci e accedi", "c'e' un altro account aperto: si esce e si trova il modulo", ruolo):
            page.goto(link)
            expect(page.locator("main")).to_contain_text(altro["email"])
            pulsante_uscita(page, "Esci e accedi", "main").click()
            expect(page).to_have_url(f"{BASE}/login")
            controlla_contenuto(page, "/login")
            assert sessioni(db, altro) == 0
        return
    with nav.controllo("/verify-email/…", "Vai alla tua area", "email confermata: si apre l'area, senza rifare l'accesso", ruolo):
        page.goto(link)
        expect(page.get_by_role("heading", level=1)).to_have_text("Email verificata")
        page.locator("main").get_by_role("link", name="Vai alla tua area", exact=True).click()
        expect(page).to_have_url(re.compile("/app/(dashboard|start)$"))
        assert db.execute("SELECT email_verified FROM users WHERE id=%s", (account["id"],)).fetchone()["email_verified"] == 1


def prova_ultimo_modulo_usato(nav, db):
    page, account = nav.page, persona(db, "business")
    db.execute("UPDATE users SET last_module='link' WHERE id=%s", (account["id"],))
    acceso = db.execute("SELECT enabled FROM module_switches WHERE key='link'").fetchone()["enabled"]
    page.goto("/login")
    rientra(page, account)
    page.wait_for_url(re.compile("/app/"))
    with nav.controllo("/", AREA, "porta allo stesso posto dell'accesso, anche con l'ultimo modulo usato", "business"):
        arrivo = page.url
        assert arrivo == BASE + ("/app/link" if acceso else "/app/start")
        page.goto("/")
        in_testata(page, AREA).click()
        expect(page).to_have_url(arrivo)
