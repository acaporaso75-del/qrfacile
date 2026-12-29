"""Pagine di esempio delle grafiche AI: menu dei moduli, stili, contatto di esempio e ritorno dopo l'accesso."""
from __future__ import annotations

import re

import pytest
from ambiente import BASE
from area_g4_ai import NOMI, STILI
from area_g8_allinea import ATTIVA, arrivo_wine, nulla_di_nuovo
from grafica_comuni2 import tabelle_della_grafica
from passi_admin_studio import entra
from passi_comuni2 import RUOLI, persona, rientra
from playwright.sync_api import expect
from strumenti import scarica

pytestmark = pytest.mark.area("g4_ai_esempi")
SENZA_WINE = {chiave: nome for chiave, nome in NOMI.items() if chiave != "wine"}


@pytest.fixture(scope="session", autouse=True)
def tabelle(dsn):
    tabelle_della_grafica(dsn)


@pytest.fixture(params=["visitatore", *RUOLI])
def ruolo(request, nav, db):
    if request.param != "visitatore":
        entra(nav, persona(db, request.param))
    return request.param


def arrivo(ruolo, indirizzo):
    """Chi e' entrato apre la pagina; al visitatore viene chiesto di accedere, ricordando dove voleva andare."""
    return f"{BASE}/login?next={indirizzo.replace('?', '%3F').replace('=', '%3D')}" if ruolo == "visitatore" else BASE + indirizzo


def intestazione(page, ruolo, titolo):
    """Quello che si legge nella pagina di arrivo."""
    if ruolo == "visitatore":
        return page.get_by_role("button", name="Entra", exact=True)
    return page.get_by_role("heading", name=titolo, exact=True)


def modulo_aperto(page, radice, chiave):
    expect(page).to_have_url(f"{BASE}{radice}/{chiave}")
    expect(page.get_by_role("heading", level=1)).to_have_text(f"{NOMI[chiave]} su misura")
    expect(page.locator('nav[aria-label="Moduli"] [aria-current="page"]')).to_have_text(NOMI[chiave])


def prova_menu_dei_moduli_negli_esempi(nav, db, ruolo):
    page, prima = nav.page, "warehouse"
    page.goto(f"/ai-demo/{prima}")
    with nav.controllo(f"/ai-demo/{prima}", "Wine", "si va ai propri vini, senza creare nulla", ruolo, ATTIVA), nulla_di_nuovo(db):
        page.locator('nav[aria-label="Moduli"]').get_by_role("link", name="Wine", exact=True).click()
        arrivo_wine(page, ruolo)
    page.goto(f"/ai-demo/{prima}")
    for chiave, nome in SENZA_WINE.items():
        with nav.controllo(f"/ai-demo/{prima}", nome, f"si vedono i tre esempi del modulo {chiave}", ruolo, f"/ai-demo/{chiave}"):
            page.locator('nav[aria-label="Moduli"]').get_by_role("link", name=nome, exact=True).click()
            modulo_aperto(page, "/ai-demo", chiave)
            expect(page.locator(".concept")).to_have_count(3)
        prima = chiave


@pytest.mark.parametrize("ruolo_interno", RUOLI)
def prova_menu_dei_moduli_nella_bozza(nav, db, ruolo_interno):
    page, prima = nav.page, "warehouse"
    entra(nav, persona(db, ruolo_interno))
    page.goto(f"/app/ai/{prima}")
    with nav.controllo(f"/app/ai/{prima}", "Wine", "si va ai propri vini, senza creare nulla", ruolo_interno, ATTIVA), nulla_di_nuovo(db):
        page.locator('nav[aria-label="Moduli"]').get_by_role("link", name="Wine", exact=True).click()
        arrivo_wine(page, ruolo_interno)
    page.goto(f"/app/ai/{prima}")
    for chiave, nome in SENZA_WINE.items():
        with nav.controllo(f"/app/ai/{prima}", nome, f"si apre la bozza del modulo {chiave}", ruolo_interno, f"/app/ai/{chiave}"):
            page.locator('nav[aria-label="Moduli"]').get_by_role("link", name=nome, exact=True).click()
            modulo_aperto(page, "/app/ai", chiave)
            expect(page.locator(f'form[action="/app/ai/{chiave}/generate"]')).to_be_visible()
        prima = chiave
    with nav.controllo(f"/app/ai/{prima}", "Centro Moduli", "si apre il Centro Moduli", ruolo_interno):
        page.get_by_role("link", name="Centro Moduli", exact=True).click()
        expect(page).to_have_url(f"{BASE}/app/start")
        expect(page).to_have_title("QRFACILE · Centro Moduli")


def prova_dagli_esempi_alla_bozza(nav, ruolo):
    page = nav.page
    for numero, chiave in enumerate(NOMI):
        scelto, pagina = numero % 3, f"/ai-demo/{chiave}"
        titolo = f"Stile {STILI[scelto]} · I tuoi dati"
        elemento = f"Personalizza · {STILI[scelto]}"
        page.goto(pagina)
        with nav.controllo(pagina, elemento, "porta alla bozza con lo stile scelto", ruolo):
            page.get_by_role("link", name=elemento, exact=True).click()
            expect(page).to_have_url(arrivo(ruolo, f"/app/ai/{chiave}?choose={scelto}"))
            expect(intestazione(page, ruolo, titolo)).to_be_visible()
        if chiave == "quiz":
            continue  # il quiz di esempio mostra le risposte e non ha questo link
        page.goto(pagina)
        esempio = page.locator(".concept").nth(scelto).locator("details.example")
        esempio.locator("summary").click()
        with nav.controllo(pagina, "Usa questo stile →", "porta alla bozza con lo stile dell'esempio", ruolo):
            esempio.get_by_role("link", name="Usa questo stile →", exact=True).click()
            expect(page).to_have_url(arrivo(ruolo, f"/app/ai/{chiave}?choose={scelto}"))
            expect(intestazione(page, ruolo, titolo)).to_be_visible()


def prova_accedi_e_centro_moduli(nav, ruolo):
    page = nav.page
    page.goto("/ai-demo/menu")
    with nav.controllo("/ai-demo/menu", "Accedi per creare la tua bozza", "porta alla bozza dello stesso modulo", ruolo):
        page.get_by_role("link", name="Accedi per creare la tua bozza", exact=True).click()
        expect(page).to_have_url(arrivo(ruolo, "/app/ai/menu"))
        expect(intestazione(page, ruolo, "Menù su misura")).to_be_visible()
    page.goto("/ai-demo/menu")
    with nav.controllo("/ai-demo/menu", "Centro Moduli", "porta al Centro Moduli", ruolo):
        page.get_by_role("link", name="Centro Moduli", exact=True).click()
        if ruolo == "visitatore":
            expect(page).to_have_url(f"{BASE}/login?next=/app/start")
        else:
            expect(page).to_have_url(f"{BASE}/app/start")
            expect(page).to_have_title("QRFACILE · Centro Moduli")


def prova_contatto_di_esempio(nav, ruolo):
    page = nav.page
    page.goto("/ai-demo/vcard")
    for esempio in page.locator("details.example").all():
        esempio.locator("summary").click()
        with nav.controllo("/ai-demo/vcard", "Scarica contatto di esempio", "si scarica un contatto inventato e valido", ruolo):
            nome, dati = scarica(page, esempio.get_by_role("link", name="Scarica contatto di esempio", exact=True))
            righe = dati.decode("utf-8").split("\r\n")
            assert nome == "esempio.vcf"
            assert (righe[0], righe[-2]) == ("BEGIN:VCARD", "END:VCARD")
            assert "FN:Luca Ferri (esempio)" in righe and "EMAIL:luca@example.invalid" in righe


def prova_dopo_l_accesso_resta_lo_stile_scelto(nav, db):
    page, account = nav.page, persona(db, "cantina")
    page.goto("/ai-demo/menu")
    with nav.controllo("/ai-demo/menu", "Personalizza · Manifesto", "dopo l'accesso si apre proprio lo stile scelto", "visitatore"):
        page.get_by_role("link", name="Personalizza · Manifesto", exact=True).click()
        expect(page).to_have_url(re.compile(r"/login\?next=/app/ai/menu"))
        rientra(page, account)
        expect(page).to_have_url(f"{BASE}/app/ai/menu?choose=1")
        expect(page.get_by_role("heading", name="Stile Manifesto · I tuoi dati", exact=True)).to_be_visible()
