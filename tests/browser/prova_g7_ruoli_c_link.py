"""QR Link spento e poi acceso: gli elementi gia' provati per altri ruoli, premuti dai ruoli che mancavano.

Le prove con l'interruttore spento vengono prima: l'app rilegge l'interruttore ogni dieci secondi.
"""
from __future__ import annotations

import pytest
from ambiente import BASE
from finto_paypal import ordini
from passi_admin_studio import arrivato, entra
from passi_comuni2 import RUOLI, persona
from playwright.sync_api import expect
from prova_g5_link_spento import APRI, AZIENDE, CREDITI, PACCHETTO, account_di, interruttore, tabelle  # noqa: F401 - fixture comprese
from sito import controlla_contenuto

pytestmark = pytest.mark.area("g7_ruoli_c_link")


@pytest.mark.parametrize("ruolo", list(RUOLI))
def prova_g7c_spento_inviti_a_registrarsi(nav, db, cantina, interruttore, ruolo):  # noqa: F811
    interruttore(False)
    page = nav.page
    entra(nav, account_di(db, ruolo, cantina))
    for nome, arrivo in (("cantina", "/register-winery"), ("studio", "/register-studio")):
        page.goto("/")
        with nav.controllo("/", nome, f"QR Link spento: si apre {arrivo}", ruolo, arrivo):
            page.locator(".sc-launch").get_by_role("link", name=nome, exact=True).click()
            expect(page).to_have_url(BASE + arrivo)
            controlla_contenuto(page, arrivo)
    for nome, arrivo in (("Registrati come studio grafico", "/register-studio"), ("Scrivi all’assistenza", "/support")):
        page.goto(AZIENDE)
        with nav.controllo(AZIENDE, nome, f"QR Link spento: si apre {arrivo}", ruolo, arrivo):
            page.locator("main").get_by_role("link", name=nome, exact=True).click()
            expect(page).to_have_url(BASE + arrivo)
            controlla_contenuto(page, arrivo)


@pytest.mark.parametrize("ruolo", ["business", "collaboratore"])
def prova_g7c_spento_logo_del_menu(nav, db, interruttore, ruolo):  # noqa: F811
    """Con QR Link spento anche per l'azienda il logo del menu porta al Centro Moduli."""
    interruttore(False)
    page = nav.page
    entra(nav, persona(db, ruolo))
    page.goto(CREDITI)
    with nav.controllo(CREDITI, "QRFACILE", "il logo del menu apre il Centro Moduli", ruolo, "/app/start"):
        page.locator(".sidebarBrand a").click()
        expect(page).to_have_url(f"{BASE}/app/start")
        assert arrivato(page, "menu")


# ------------------------------------------------------------------ interruttore acceso

DEL_PACCHETTO = {"condizioni": "/terms", "l’informativa privacy": "/privacy", "apri Link e verifica le condizioni del modulo": "/app/link"}


@pytest.mark.parametrize("ruolo", ["cantina", "studio", "collaboratore"])
def prova_g7c_acceso_dai_crediti_alle_condizioni(nav, db, cantina, interruttore, ruolo):  # noqa: F811
    interruttore(True)
    page, account = nav.page, account_di(db, ruolo, cantina)
    entra(nav, account)
    page.goto(CREDITI)
    expect(page.locator(PACCHETTO)).to_have_count(0)
    with nav.controllo(CREDITI, APRI, "si aprono le condizioni da accettare prima dell'acquisto", ruolo, "/app/link"):
        page.locator("main").get_by_role("link", name=APRI, exact=True).click()
        expect(page).to_have_url(f"{BASE}/app/link")
        expect(page.locator("#link-accept")).to_be_visible()
    page.locator("#link-accept").check()
    page.get_by_role("button", name="Accetto e continuo", exact=True).click()
    expect(page.get_by_text("Condizioni accettate")).to_be_visible()
    for nome, arrivo in DEL_PACCHETTO.items():
        page.goto(CREDITI)
        with nav.controllo(CREDITI, nome, f"accettate le condizioni il pacchetto si acquista; il collegamento apre {arrivo}", ruolo, arrivo):
            page.locator(PACCHETTO).get_by_role("link", name=nome, exact=True).click()
            expect(page).to_have_url(BASE + arrivo)
            if arrivo == "/app/link":
                expect(page.locator("#link-accept")).to_have_count(0)
                expect(page.locator('main a[href="/app/link/new"]').first).to_be_visible()
            else:
                controlla_contenuto(page, arrivo)
    assert ordini(db, account) == []
