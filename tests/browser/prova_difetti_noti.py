"""Difetti in file di altri: questa prova serve a mostrarli una volta, poi esce dalla suite."""
from __future__ import annotations

import re

import pytest
from ambiente import SITO_FINTO
from playwright.sync_api import expect
from prova_altri_moduli import crea, entra, esterni
from strumenti_moduli import compila, rete_lenta

pytestmark = pytest.mark.area("difetti_noti")


def prova_qr_link_doppio_clic(nav, db, cantina):
    page = nav.page
    entra(nav, cantina)
    page.goto("/app/new-external")
    with nav.controllo("/app/new-external", "Crea QR Link", "doppio clic con la rete lenta: un solo QR"):
        page.get_by_label("URL destinazione").fill(f"{SITO_FINTO}/estate")
        with rete_lenta(page):
            page.get_by_role("button", name="Crea QR Link", exact=True).click(click_count=2, delay=150)
        expect(page.get_by_text("QR creato")).to_be_visible()
        page.wait_for_timeout(500)
        assert len(esterni(db, cantina)) == 1


def prova_quarto_qr_link_senza_crediti(nav, db, cantina):
    page = nav.page
    entra(nav, cantina)
    for _ in range(3):
        crea(page, f"{SITO_FINTO}/estate")
        expect(page.get_by_text("QR creato")).to_be_visible()
    with nav.controllo("/app/new-external", "Crea QR Link", "senza crediti: un avviso spiega perché si arriva ai pacchetti"):
        crea(page, f"{SITO_FINTO}/estate")
        expect(page).to_have_url(re.compile("/app/billing"))
        expect(page.get_by_role("alert")).to_be_visible()


@pytest.mark.parametrize("caso", ["nuovo", "esistente"])
def prova_biglietto_doppio_clic(nav, db, cantina, caso):
    page = nav.page
    entra(nav, cantina)
    page.goto("/app/business-cards/new")
    compila(page, {"first_name": "Anna", "last_name": "Verdi"})
    if caso == "esistente":
        page.get_by_role("button", name="Salva bozza", exact=True).click()
        expect(page).to_have_url(re.compile("[0-9a-f]{24}$"))
        compila(page, {"first_name": "Maria"})
    with nav.controllo("/app/business-cards/new", "Salva bozza", f"{caso}: doppio clic con la rete lenta, un biglietto e nessun errore"):
        with rete_lenta(page):
            page.get_by_role("button", name="Salva bozza", exact=True).click(click_count=2, delay=150)
        expect(page.get_by_role("heading", name="Biglietto digitale", exact=True)).to_be_visible()
        page.wait_for_timeout(500)
        assert db.execute("SELECT count(*) AS n FROM business_cards WHERE owner_user_id=%s", (cantina["id"],)).fetchone()["n"] == 1
