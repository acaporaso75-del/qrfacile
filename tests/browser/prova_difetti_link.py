"""Difetto in un file di altri: questa prova serve a mostrarlo una volta, poi esce dalla suite."""
import re

import pytest
from playwright.sync_api import expect
from prova_link import azienda, entra_nel_modulo, modulo_link  # noqa: F401 - fixture comprese
from strumenti_moduli import rete_lenta, righe

pytestmark = pytest.mark.area("difetti_link")


def prova_nuovo_qr_doppio_clic(nav, db, azienda):  # noqa: F811
    page = nav.page
    entra_nel_modulo(nav, azienda)
    page.goto("/app/link/new")
    page.get_by_label("Nome del QR (lo vedi solo tu)").fill("Una sola volta")
    with nav.controllo("/app/link/new", "Crea il QR", "doppio clic con la rete lenta: un solo QR", "business"):
        with rete_lenta(page):
            page.get_by_role("button", name="Crea il QR", exact=True).click(click_count=2, delay=150)
        expect(page).to_have_url(re.compile(r"/app/link/\d+$"))
        page.wait_for_timeout(500)
        assert len(righe(db, azienda, "link")) == 1
