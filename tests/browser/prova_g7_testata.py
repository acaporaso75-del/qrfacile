"""Guide, note legali e supporto da chi e' gia' entrato e dal visitatore; /login per cambiare account; servizi di assistenza."""
from __future__ import annotations

from urllib.parse import quote

import pytest
from ambiente import BASE
from area_g7_testata import CAMBIA, VAI, area_di, avviso_account
from passi_comuni2 import RUOLI, persona, rientra, sessioni
from playwright.sync_api import expect
from sito import controlla_contenuto
from strumenti import pulsante_uscita
from strumenti_moduli import larghezza_in_piu

pytestmark = pytest.mark.area("g7_testata")
AREA = "La tua area"
PAGINE = ("/legal", "/privacy", "/cookies", "/terms", "/trust", "/support", "/guide", "/register-interest")
OGGETTI = {
    "start": "Pacchetto QR vino Start", "pro": "Pacchetto QR vino Cantina", "plus": "Pacchetto QR vino Business",
    "generic_10": "Pacchetto QR Link", "assistenza_start": "Avvio assistito base", "assistenza_completa": "Avvio assistito cantina",
    "assistenza_continuativa": "Assistenza QRFACILE Continuativa",
    "pass_link": "Piano Link dinamico", "pass_marketing": "Piano Marketing", "pass_vcard": "Piano Biglietti", "pass_menu": "Piano Menù",
    "pass_events": "Piano Eventi", "pass_quiz": "Piano Quiz", "pass_warehouse": "Piano Magazzino", "pass_ai": "Grafica AI",
    "pass_business": "Piano Business", "pass_professional": "Piano Professional",
}


@pytest.fixture(params=list(RUOLI))
def account(request, db):
    account = persona(db, request.param)
    if request.param == "cantina":
        db.execute("INSERT INTO wineries (owner_user_id, name, created_at) VALUES (%s,%s,1)",
                   (account["id"], f"Cantina Collegata {account['codice']}"))
    return account


def entra(nav, account):
    nav.entra(account["email"], account["parola"])
    nella_sua_area(nav.page, account)


def nella_sua_area(page, account):
    expect(page).to_have_url(area_di(account["ruolo"]))
    expect(page.locator(".sidebarUserEmail")).to_have_text(account["email"])


def prova_dalle_pagine_alla_propria_area(nav, db, account):
    page, ruolo = nav.page, account["ruolo"]
    entra(nav, account)
    for pagina in PAGINE:
        with nav.controllo(pagina, AREA, "al posto di «Accedi»: apre l'area di chi e' entrato", ruolo):
            risposta = page.goto(pagina)
            assert risposta.headers["cache-control"] == "private, no-store" and "cookie" in risposta.headers["vary"].lower()
            expect(page.locator('a[href="/login"]')).to_have_count(0)
            assert larghezza_in_piu(nav, page) == 0
            page.get_by_role("link", name=AREA, exact=True).first.click()
            nella_sua_area(page, account)
    page.goto("/guide")
    with nav.controllo("/guide", AREA, "anche il pulsante nel riquadro in alto", ruolo):
        page.locator("main").get_by_role("link", name=AREA, exact=True).click()
        nella_sua_area(page, account)
    assert sessioni(db, account) == 1


def prova_visitatore(nav):
    page = nav.page
    for pagina in PAGINE:
        with nav.controllo(pagina, "Accedi", "il visitatore vede «Accedi» e trova il modulo", "visitatore"):
            page.goto(pagina)
            expect(page.get_by_role("link", name=AREA, exact=True)).to_have_count(0)
            page.get_by_role("link", name="Accedi", exact=True).first.click()
            expect(page).to_have_url(f"{BASE}/login")
            controlla_contenuto(page, "/login")


def prova_usare_un_altro_account(nav, db, account):
    page, ruolo, altro = nav.page, account["ruolo"], persona(db, "business" if account["ruolo"] == "studio" else "studio")
    entra(nav, account)
    page.goto("/login")
    avviso_account(page, account["email"])
    assert larghezza_in_piu(nav, page) == 0
    with nav.controllo("/login", VAI, "si apre la propria area, con la stessa sessione", ruolo):
        page.locator("main").get_by_role("link", name=VAI, exact=True).click()
        nella_sua_area(page, account)
        assert sessioni(db, account) == 1
    page.goto("/login")
    with nav.controllo("/login", CAMBIA, "la sessione si chiude, si trova il modulo e si entra con l'altro account", ruolo):
        pulsante_uscita(page, CAMBIA, "main").click()
        expect(page).to_have_url(f"{BASE}/login")
        controlla_contenuto(page, "/login")
        assert sessioni(db, account) == 0
        rientra(page, altro)
        nella_sua_area(page, altro)


@pytest.mark.parametrize("ruolo", ["visitatore", "cantina"])
def prova_servizio_chiesto_all_assistenza(nav, db, ruolo):
    """Non si apre nessuna posta: si controlla l'indirizzo esatto che il browser ha provato ad aprire."""
    page = nav.page
    if ruolo == "cantina":
        entra(nav, persona(db, "cantina"))
    for codice, nome in OGGETTI.items():
        indirizzo = f"mailto:info@enolab.it?subject=QRFacile%20-%20{quote(nome)}"
        nav.ammetti(f"richiesta esterna non riuscita: {indirizzo}")
        page.goto(f"/support?subject={codice}")
        expect(page.get_by_text(f"Richiesta: {nome}", exact=True)).to_be_visible()
        with nav.controllo("/support", "info@enolab.it", f"{codice}: apre un'email con oggetto «{nome}»", ruolo):
            with page.expect_event("requestfailed", lambda r, atteso=indirizzo: r.url == atteso):
                page.get_by_role("link", name="info@enolab.it", exact=True).click()
            controlla_contenuto(page, "/support")
    page.goto("/support?subject=pass_inesistente")
    controlla_contenuto(page, "/support")
    expect(page.get_by_text("Richiesta:")).to_have_count(0)
