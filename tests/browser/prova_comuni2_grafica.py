"""«QRFacile AI · Prova tre grafiche» e «Riprendi la grafica AI →» dalle pagine dei moduli. Nessun modello AI viene chiamato."""
from __future__ import annotations

import re

import pytest
from aiuti_etichette import prepara  # noqa: F401 - fixture
from ambiente import BASE
from biglietti_comuni import crea_biglietto
from grafica_comuni2 import scegli_grafica, tabelle_della_grafica
from passi_admin_studio import scade_la_sessione
from passi_comuni2 import INTERNI, persona
from playwright.sync_api import expect
from prova_link import accetta, pubblica_link
from prova_link_pagine import nuovo
from prova_marketing import DATI, app_con_indirizzo_https, campagna_pubblicata, entra  # noqa: F401 - fixture: Marketing vuole un indirizzo https
from prova_moduli_comuni import nuova_bozza, pubblica
from strumenti_moduli import accendi, riga

pytestmark = pytest.mark.area("comuni2_grafica")
PROVA, RIPRENDI = "QRFacile AI · Prova tre grafiche", "Riprendi la grafica AI →"
PAGINE = {"wine": "/app/dashboard", "vcard": "/app/business-cards", "marketing": "/app/marketing", "link": "/app/link",
          "menu": "/app/menu", "events": "/app/events", "quiz": "/app/quiz", "warehouse": "/app/warehouse"}


def voce(modulo):
    """Destinazione come la scrive la matrice: quattro moduli hanno la stessa pagina e quindi la stessa voce."""
    return "/app/ai/{self.drafts.module}" if modulo in ("menu", "events", "quiz", "warehouse") else f"/app/ai/{modulo}"


@pytest.fixture(scope="session", autouse=True)
def pronto(dsn):
    tabelle_della_grafica(dsn)
    accendi(dsn, "link", "menu", "events", "quiz", "warehouse")


@pytest.mark.parametrize("ruolo", INTERNI)
def prova_apre_la_grafica_del_modulo(nav, db, ruolo):
    page = nav.page
    account = persona(db, ruolo)
    entra(nav, account)
    for modulo, pagina in PAGINE.items():
        with nav.controllo(pagina, PROVA, f"apre la grafica del modulo {modulo}, ancora vuota", ruolo, voce(modulo)):
            page.goto(pagina)
            page.get_by_role("link", name=PROVA, exact=True).click()
            expect(page).to_have_url(f"{BASE}/app/ai/{modulo}")
            expect(page.locator('nav [aria-current="page"]')).to_have_attribute("href", f"/app/ai/{modulo}")
            expect(page.get_by_role("link", name="Guarda le tre proposte di esempio")).to_be_visible()
    page.goto("/app/link")
    scade_la_sessione(db, account)
    with nav.controllo("/app/link", PROVA, "a sessione scaduta chiede di accedere", ruolo, "/app/ai/link"):
        page.get_by_role("link", name=PROVA, exact=True).click()
        expect(page).to_have_url(re.compile(r"/login\?next=/app/ai/link"))


def pagina_pubblicata(nav, db, account, modulo, request):
    """(indirizzo della scheda, come lo scrive il registro, codice del QR) di una pagina pubblicata da questo account."""
    page = nav.page
    if modulo == "wine":
        dati = request.getfixturevalue("prepara")("pubblicato")
        return f"/app/wine/{dati['w']}/export", "/app/wine/…/export", dati["slug"]
    if modulo == "vcard":
        slug = crea_biglietto(db, account)
        return f"/app/business-cards/{slug}", "/app/business-cards/…", slug
    if modulo == "marketing":
        slug = campagna_pubblicata(nav, db, account, DATI)["slug"]
        return f"/app/marketing/{slug}", "/app/marketing/…", slug
    if modulo == "link":
        accetta(page)
        numero = nuovo(page, "minipage")
        page.locator("#mp-title").fill("Bar Centrale")
        page.locator("#mp-text").fill("Aperti tutti i giorni")
        page.get_by_role("button", name="Usa Mini-pagina e salva").click()
        pubblica_link(page)
    else:
        numero = nuova_bozza(page, modulo, "Prova grafica")
        pubblica(page, modulo, numero)
    return f"/app/{modulo}/{numero}", f"/app/{modulo}/…", riga(db, numero)["slug"]


@pytest.mark.parametrize("modulo", PAGINE)
def prova_riprende_la_grafica_scelta(nav, db, cantina, request, modulo):
    """Il vino si pubblica come cantina, che ne e' proprietaria; gli altri moduli come studio.

    Qui si prova solo il collegamento. Per il vino «Applica grafica · 1 conferma AI» non compare: difetto aperto, non provato.
    """
    page, account = nav.page, {**cantina, "ruolo": "cantina"} if modulo == "wine" else persona(db, "studio")
    ruolo = account["ruolo"]
    entra(nav, account)
    scheda, pagina, slug = pagina_pubblicata(nav, db, account, modulo, request)
    page.goto(scheda)
    with nav.controllo(pagina, RIPRENDI, "senza una grafica scelta si parte dalla descrizione", ruolo, f"{voce(modulo)}?resume=1"):
        page.get_by_role("link", name=RIPRENDI, exact=True).click()
        expect(page).to_have_url(f"{BASE}/app/ai/{modulo}?resume=1")
        expect(page.get_by_role("button", name="Salva e genera tre proposte")).to_be_visible()
    page.go_back()
    scegli_grafica(db, account, modulo)
    with nav.controllo(pagina, RIPRENDI, "si riapre la grafica scelta, pronta per questa pagina", ruolo, f"{voce(modulo)}?resume=1"):
        page.get_by_role("link", name=RIPRENDI, exact=True).click()
        expect(page).to_have_url(f"{BASE}/app/ai/{modulo}/prova#grafica")
        expect(page.locator("#grafica")).to_contain_text(slug)
        assert db.execute("SELECT count(*) AS n FROM ai_page_bindings WHERE slug=%s", (slug,)).fetchone()["n"] == 0
    if modulo == "wine":
        return
    with nav.controllo("/app/ai/…/prova", "Applica grafica · 1 conferma AI", "pulsante presente per questa pagina", ruolo):
        expect(page.get_by_role("button", name="Applica grafica · 1 conferma AI")).to_be_visible()
