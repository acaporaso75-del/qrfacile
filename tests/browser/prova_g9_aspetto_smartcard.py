"""SmartCard, biglietto aperto e ordini, mai fotografati. Il pagamento e' su un PayPal finto e locale."""
from __future__ import annotations

import pytest
from aiuti_etichette import Errori
from area_g9_aspetto_scatti import casella_accanto, foto
from biglietti_comuni import ELENCO, accedi, crea_biglietto, immagine
from finto_paypal import chromium, paypal, su_paypal  # noqa: F401 - fixture comprese
from playwright.sync_api import expect
from prova_smartcard import attiva_prova
from prova_smartcard_acquisto import IN_CORSO, cliente, prepara, tabelle_delle_vendite  # noqa: F401 - fixture comprese

pytestmark = pytest.mark.area("g9_aspetto_smartcard")
RUOLO = "cantina"


def prova_g9_smartcard(nav, db, cantina):
    accedi(nav, cantina)
    with Errori() as errori:
        slug = crea_biglietto(db, cantina, photo=immagine("#d9c3ae"))
        foto(nav, errori, RUOLO, "smartcard-offerta", ELENCO, aperti=True)
        foto(nav, errori, RUOLO, "biglietto-aperto", f"{ELENCO}/{slug}", aperti=True)
        with errori.voce("casella «Rimuovi fotografia»"):
            casella_accanto(nav.page.locator("input[name=remove_photo]"))
        attiva_prova(db, cantina)
        foto(nav, errori, RUOLO, "smartcard-prova-attiva", ELENCO, aperti=True)
        foto(nav, errori, RUOLO, "smartcard-kit", f"{ELENCO}/{slug}/social", aperti=True)
        foto(nav, errori, "visitatore", "biglietto-con-foto", f"/c/{slug}")


def prova_g9_ordini(nav, paypal, cliente):  # noqa: F811
    page, altra = nav.page, nav.contesto.new_page()
    nav.ammetti("status of 4")
    with Errori() as errori:
        foto(nav, errori, RUOLO, "smartcard-acquisto", ELENCO, aperti=True)
        for casella in page.locator("input[name=fiscal_confirmation]").all():
            with errori.voce("casella della conferma prima di pagare"):
                casella_accanto(casella)
        pulsante, secondo = prepara(page), prepara(altra)
        pulsante.click()
        su_paypal(page, "9,90")
        secondo.click()
        expect(altra.get_by_text(IN_CORSO)).to_be_visible()
        foto(nav, errori, RUOLO, "ordine-gia-avviato", page=altra)
        foto(nav, errori, RUOLO, "ordini-in-attesa", "/app/billing", aperti=True, page=altra)
        page.get_by_role("link", name="Paga ora").click()
        page.locator("#smartcard").wait_for()
        foto(nav, errori, RUOLO, "smartcard-pagata")
        foto(nav, errori, RUOLO, "ordini-pagati", "/app/billing", aperti=True)


def prova_g9_pagamento_annullato(nav, paypal, cliente):  # noqa: F811
    page = nav.page
    with Errori() as errori:
        prepara(page).click()
        su_paypal(page, "9,90")
        page.get_by_role("link", name="Annulla e torna").click()
        page.wait_for_load_state()
        foto(nav, errori, RUOLO, "ordine-annullato")
