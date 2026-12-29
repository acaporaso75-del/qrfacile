"""Pacchetti acquistati su PayPal finto e locale da collaboratore e amministratore. Nessun addebito vero."""
from __future__ import annotations

import prova_acquisti_link
import pytest
from ambiente import BASE
from area_g5_ruoli_app import db, nav, persona, ruoli, solo  # noqa: F401 - fixture comprese
from area_g7_prezzi_testi import ARRIVO_PREVENTIVO, PREVENTIVO
from finto_paypal import chromium, entra, ordini, paypal  # noqa: F401 - fixture comprese
from playwright.sync_api import expect
from prova_acquisti import START_PREZZI
from prova_acquisti_link import azienda, vendite_link  # noqa: F401 - fixture

pytestmark = pytest.mark.area("g7_ruoli_c_crediti")
chi = ruoli("collaboratore", "admin")


@pytest.fixture
def nuovo_studio(persona):  # noqa: F811
    """La prova dello studio: qui compra la persona del ruolo provato."""
    return lambda: persona


prova_acquisto_riuscito = solo(prova_acquisti_link.prova_acquisto_riuscito, "ruolo", ["studio"])


def prova_g7c_crediti_vino_a_preventivo(nav, db, persona):  # noqa: F811
    page = nav.page
    entra(nav, persona)
    page.goto("/pricing")
    expect(page.get_by_role("button", name=START_PREZZI, exact=True)).to_have_count(0)
    with nav.controllo("/pricing", PREVENTIVO, "chi non ha una cantina sua viene portato alla richiesta di preventivo, senza ordini"):
        page.locator(".priceCard").first.get_by_role("link", name=PREVENTIVO, exact=True).click()
        expect(page).to_have_url(BASE + ARRIVO_PREVENTIVO)
        expect(page.get_by_role("heading", name="Supporto e assistenza", exact=True)).to_be_visible()
        assert ordini(db, persona) == []
