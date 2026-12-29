"""Pannello Shield: il pulsante «Worklist Marta» porta all'indirizzo configurato.

La lista di lavoro e' un altro programma, che in produzione sta dietro lo stesso dominio. Qui l'indirizzo
/marta/... e' inoltrato al sito finto locale, come farebbe il server davanti all'app: la lista vera non e' provata.
"""
from __future__ import annotations

import re

import pytest
from ambiente import BASE, PORTA_SITO, crea_account
from area_admin_shield import COLLEGAMENTO_MARTA
from passi_admin_studio import entra
from playwright.sync_api import expect
from strumenti_moduli import larghezza_in_piu

pytestmark = pytest.mark.area("g5_lista_marta")
PAGINA = "/admin/shield"


def inoltra(route):
    route.fulfill(response=route.fetch(url=route.request.url.replace(BASE, f"http://127.0.0.1:{PORTA_SITO}", 1)))


def prova_g5_lista_marta(nav, db):
    page = nav.page
    entra(nav, crea_account(db, "admin"))
    page.context.route(re.compile("^" + re.escape(BASE + COLLEGAMENTO_MARTA) + "$"), inoltra)
    page.goto(PAGINA)
    with nav.controllo(PAGINA, "Worklist Marta", f"apre {BASE}{COLLEGAMENTO_MARTA}, l'indirizzo configurato", "admin"):
        page.locator("main").get_by_role("link", name="Worklist Marta", exact=True).click()
        expect(page).to_have_url(f"{BASE}{COLLEGAMENTO_MARTA}")
        expect(page.get_by_role("heading", level=1)).to_have_text(f"Listino {COLLEGAMENTO_MARTA}")
    page.go_back()
    expect(page).to_have_url(f"{BASE}{PAGINA}")
    assert larghezza_in_piu(nav, page) == 0
