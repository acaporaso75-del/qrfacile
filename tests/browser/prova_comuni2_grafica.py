"""«QRFacile AI · Prova tre grafiche», «Riprendi la grafica AI →» e «Applica grafica · 1 conferma AI» per gli otto moduli.

Le tre proposte sono gia' scritte nel database (grafica_comuni2.py): nessun modello AI viene chiamato.
"""
from __future__ import annotations

import re

import pytest
from aiuti_etichette import prepara  # noqa: F401 - fixture
from ambiente import BASE
from biglietti_comuni import crea_biglietto
from grafica_comuni2 import confermate, fascia, grafica_applicata, scegli_grafica, tabelle_della_grafica
from passi_admin_studio import scade_la_sessione
from passi_comuni2 import INTERNI, persona
from playwright.sync_api import expect
from prova_link import accetta, pubblica_link
from prova_link_pagine import nuovo
from prova_marketing import DATI, app_con_indirizzo_https, campagna_pubblicata, entra  # noqa: F401 - fixture: Marketing vuole un indirizzo https
from prova_moduli_comuni import MODULI, nuova_bozza, pubblica
from strumenti_moduli import accendi, riga

pytestmark = pytest.mark.area("comuni2_grafica")
PROVA, RIPRENDI = "QRFacile AI · Prova tre grafiche", "Riprendi la grafica AI →"
PAGINE = {"wine": "/app/dashboard", "vcard": "/app/business-cards", "marketing": "/app/marketing", "link": "/app/link",
          "menu": "/app/menu", "events": "/app/events", "quiz": "/app/quiz", "warehouse": "/app/warehouse"}
GRAFICA, APPLICA, RIPRISTINA = "/app/ai/…/prova", "Applica grafica · 1 conferma AI", "Ripristina grafica originale"
APPLICATA = "Grafica applicata · QR invariato"
APERTURA = {"wine": "/e/", "vcard": "/c/", "marketing": "/m/", "link": "/d/", **{m: v["prefisso"] for m, v in MODULI.items()}}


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
            expect(page.locator('nav [aria-current="page"]')).to_have_count(0 if modulo == "wine" else 1)  # Wine nel menu porta ai vini
            expect(page.locator(f'form[action="/app/ai/{modulo}/generate"]')).to_be_visible()
            if modulo != "wine":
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
    """Il vino si pubblica come cantina, che ne e' proprietaria; gli altri moduli come studio."""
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


@pytest.mark.parametrize("modulo", PAGINE)
def prova_applica_la_grafica(nav, db, cantina, request, modulo):
    """Si applica, si vede sulla pagina aperta dallo stesso QR e si toglie."""
    page, account = nav.page, {**cantina, "ruolo": "cantina"} if modulo == "wine" else persona(db, "studio")
    ruolo = account["ruolo"]
    entra(nav, account)
    page.goto("/app/piani")
    page.get_by_role("button", name="Avvia 90 giorni gratis", exact=True).click()
    expect(page.get_by_text(re.compile("Prova attiva fino al"))).to_be_visible()
    _, _, slug = pagina_pubblicata(nav, db, account, modulo, request)
    grafica = scegli_grafica(db, account, modulo)
    segno = fascia(modulo, account)

    def pagina_del_qr():
        risposta = page.goto(f"{APERTURA[modulo]}{slug}")
        assert risposta.status == 200
        return risposta.text()

    originale = pagina_del_qr()
    assert segno not in originale
    page.goto(f"/app/ai/{modulo}/prova")
    with nav.controllo(GRAFICA, APPLICA, f"{modulo}: grafica salvata per questa pagina con una sola conferma", ruolo):
        page.get_by_role("button", name=APPLICA, exact=True).click()
        expect(page).to_have_url(f"{BASE}/app/ai/{modulo}/prova#grafica")
        expect(page.get_by_text(APPLICATA, exact=True)).to_be_visible()
        expect(page.get_by_role("button", name=APPLICA)).to_have_count(0)
        assert grafica_applicata(db, account) == [(modulo, slug, grafica)]
        conferma, = confermate(db, account)
        assert conferma.startswith(f"page:{modulo}:{slug}:")
    with nav.controllo(f"{APERTURA[modulo]}…", "pagina aperta dal QR", f"{modulo}: stesso indirizzo, con la grafica scelta", ruolo):
        assert segno in pagina_del_qr()
        expect(page.locator("body > div").first).to_be_visible()
    page.goto(f"/app/ai/{modulo}/prova")
    if modulo == "wine":
        with nav.controllo(GRAFICA, "Apri esportazione QR Wine", "si apre l'esportazione di questo vino", ruolo):
            page.get_by_role("link", name="Apri esportazione QR Wine", exact=True).click()
            expect(page).to_have_url(re.compile(r"/app/wine/\d+/export$"))
        page.go_back()
    with nav.controllo(GRAFICA, RIPRISTINA, f"{modulo}: torna la pagina di prima", ruolo):
        page.get_by_role("button", name=RIPRISTINA, exact=True).click()
        expect(page.get_by_role("button", name=APPLICA, exact=True)).to_be_visible()
        expect(page.get_by_text(APPLICATA, exact=True)).to_have_count(0)
        assert grafica_applicata(db, account) == []
        assert segno not in pagina_del_qr()


def prova_senza_prova_gratuita_il_vino_resta_uguale(nav, db, cantina, request):
    """Senza un piano la conferma e' rifiutata e non si salva nulla."""
    page, account = nav.page, {**cantina, "ruolo": "cantina"}
    entra(nav, account)
    pagina_pubblicata(nav, db, account, "wine", request)
    scegli_grafica(db, account, "wine")
    page.goto("/app/ai/wine/prova")
    nav.ammetti("403")
    with nav.controllo(GRAFICA, APPLICA, "vino senza piano: rifiutata, nessun dato salvato", "cantina"):
        page.get_by_role("button", name=APPLICA, exact=True).click()
        expect(page.get_by_text("Avvia la prova gratuita")).to_be_visible()
        assert grafica_applicata(db, account) == [] and confermate(db, account) == []
