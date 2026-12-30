"""Servizi di assistenza nei crediti, come in vendita reale: niente «Paga», si apre l'assistenza."""
from __future__ import annotations

import pytest
from ambiente import BASE
from finto_paypal import ordini
from passi_admin_studio import entra
from playwright.sync_api import expect
from prova_g5_link_spento import account_di, tabelle  # noqa: F401 - fixture compresa
from sito import controlla_contenuto
from strumenti_moduli import larghezza_in_piu

pytestmark = pytest.mark.area("g6_assistenza")
CHIEDI = "Chiedi all’assistenza"
SERVIZI = {"Avvio assistito base": ("79€", "assistenza_start"), "Avvio assistito cantina": ("149€", "assistenza_completa"),
           "Assistenza QRFACILE Continuativa": ("1200€ / anno", "assistenza_continuativa")}


@pytest.mark.parametrize("ruolo", ["cantina", "studio", "collaboratore", "admin"])
def prova_g6_servizi_con_assistenza(nav, db, cantina, ruolo):
    page, account = nav.page, account_di(db, ruolo, cantina)
    entra(nav, account)
    for nome, (prezzo, codice) in SERVIZI.items():
        arrivo = f"/support?subject={codice}"
        page.goto("/app/billing")
        scheda = page.locator("main .billingPack").filter(has=page.get_by_text(nome, exact=True))
        expect(scheda).to_have_count(1)
        expect(scheda.locator(".billingPackPrice")).to_have_text(prezzo)
        expect(scheda).to_contain_text("non si acquista online")
        expect(scheda.locator("form, button")).to_have_count(0)
        assert larghezza_in_piu(nav, page) == 0
        with nav.controllo("/app/billing", CHIEDI, f"{nome}: si apre l'assistenza col servizio scelto", ruolo, arrivo):
            scheda.get_by_role("link", name=CHIEDI, exact=True).click()
            expect(page).to_have_url(BASE + arrivo)
            controlla_contenuto(page, arrivo)
    assert ordini(db, account) == []


def prova_g6_aziende_senza_servizi(nav, db, cantina):
    page = nav.page
    entra(nav, account_di(db, "business", cantina))
    with nav.controllo("/app/billing", CHIEDI, "l'azienda vede solo il pacchetto QR Link, come prima", "business"):
        page.goto("/app/billing")
        expect(page.locator("main .billingPack")).to_have_count(1)
        expect(page.get_by_role("link", name=CHIEDI)).to_have_count(0)
