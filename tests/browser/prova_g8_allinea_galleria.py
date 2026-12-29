"""Nella galleria della home «Wine ↗» apre i vini e «Esempio» mostra la scheda dimostrativa: a mano e da tastiera."""
from __future__ import annotations

import pytest
from area_g4_sito import con_tab
from area_g8_allinea import APRI, ATTIVA, arrivo_wine, nulla_di_nuovo
from passi_admin_studio import entra
from passi_comuni2 import RUOLI, persona
from playwright.sync_api import expect
from prova_sito_accesi import moduli_accesi  # noqa: F401 - fixture
from strumenti_moduli import larghezza_in_piu

pytestmark = pytest.mark.area("g8_allinea_galleria")


@pytest.fixture(params=["visitatore", *RUOLI])
def ruolo(request, nav, db):
    if request.param != "visitatore":
        entra(nav, persona(db, request.param))
    return request.param


def prova_g8_wine_dalla_galleria(nav, db, ruolo):
    page = nav.page
    page.goto("/")
    assert larghezza_in_piu(nav, page) == 0
    voce = page.locator(".q8pick .wineEntry").get_by_role("link", name=APRI, exact=True)
    page.locator(".q8pick label", has=page.locator("input[value=link]")).click()
    expect(page.locator("#sample-wine")).to_be_hidden()
    page.locator(".q8pick label", has_text="Esempio").click()
    expect(page.locator("#sample-wine")).to_be_visible()
    with nav.controllo("/", APRI, "dalla galleria: si aprono i propri vini, senza creare nulla", ruolo, ATTIVA), nulla_di_nuovo(db):
        voce.click()
        arrivo_wine(page, ruolo)
    if ruolo == "visitatore":
        page.goto("/")
        with nav.controllo("/", APRI, "da sola tastiera", ruolo, ATTIVA):
            con_tab(page, voce)
            page.keyboard.press("Enter")
            arrivo_wine(page, ruolo)
