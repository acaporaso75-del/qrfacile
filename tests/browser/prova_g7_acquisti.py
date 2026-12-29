"""Vendite online chiuse: i pacchetti vino portano all'assistenza; con QR Link spento l'azienda legge solo ciò che la riguarda."""
from __future__ import annotations

import re

import pytest
from ambiente import BASE
from finto_paypal import ordini
from passi_admin_studio import entra
from playwright.sync_api import expect
from prova_g5_link_spento import account_di, interruttore, tabelle  # noqa: F401 - fixture comprese
from sito import controlla_contenuto
from strumenti_moduli import larghezza_in_piu

pytestmark = pytest.mark.area("g7_acquisti")
CREDITI, CHIEDI = "/app/billing", "Chiedi all’assistenza"
VINO = {"start": ("Start", "29€"), "pro": ("Cantina", "79€"), "plus": ("Business", "199€")}


def prova_g7_azienda_senza_vino(nav, db, cantina, interruttore):  # noqa: F811
    interruttore(False)
    page = nav.page
    entra(nav, account_di(db, "business", cantina))
    with nav.controllo(CREDITI, "testo della pagina", "QR Link spento: niente vino, si legge che Link non è attivo", "business"):
        page.goto(CREDITI)
        corpo = page.locator(".billingWrap")
        expect(corpo).not_to_contain_text(re.compile("vino|bottigli|lott[oi]|multi-cantina", re.I))
        expect(corpo.locator(".billingNotice")).to_contain_text("QRFacile Link non è attivo in questo momento")
        expect(corpo.locator(".billingHeroCard")).to_have_count(1)
        expect(corpo.locator(".billingGeneric b")).to_be_visible()
        assert larghezza_in_piu(nav, page) == 0


def prova_g7_vino_con_assistenza(nav, db, cantina):
    page, account = nav.page, account_di(db, "cantina", cantina)
    entra(nav, account)
    for codice, (nome, prezzo) in VINO.items():
        arrivo = f"/support?subject={codice}"
        page.goto(CREDITI)
        scheda = page.locator("main .billingPack").filter(has=page.locator(".billingPackName").get_by_text(nome, exact=True))
        expect(scheda).to_have_count(1)
        expect(scheda.locator(".billingPackPrice")).to_have_text(prezzo)
        expect(scheda).to_contain_text("non si acquista online")
        expect(scheda.locator("form, button")).to_have_count(0)
        assert larghezza_in_piu(nav, page) == 0
        with nav.controllo(CREDITI, CHIEDI, f"{nome}: si apre l'assistenza col pacchetto scelto", "cantina", arrivo):
            scheda.get_by_role("link", name=CHIEDI, exact=True).click()
            expect(page).to_have_url(BASE + arrivo)
            controlla_contenuto(page, arrivo)
    assert ordini(db, account) == []


@pytest.mark.parametrize("ruolo", ["studio", "collaboratore", "admin"])
def prova_g7_vino_solo_alla_cantina(nav, db, cantina, ruolo):
    page = nav.page
    entra(nav, account_di(db, ruolo, cantina))
    with nav.controllo(CREDITI, CHIEDI, "solo i 3 servizi, nessun pacchetto vino, come prima", ruolo):
        page.goto(CREDITI)
        expect(page.locator("main .billingPack").get_by_role("link", name=CHIEDI)).to_have_count(3)
        for codice in VINO:
            expect(page.locator(f'main a[href="/support?subject={codice}"]')).to_have_count(0)
