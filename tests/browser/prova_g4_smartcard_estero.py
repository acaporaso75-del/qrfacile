"""Area g4_smartcard_estero: preventivo rifiutato, si torna ai biglietti e non nasce nessun ordine."""
from __future__ import annotations

import re

import pytest
from biglietti_comuni import ELENCO
from finto_paypal import chromium, ordini, paypal  # noqa: F401
from playwright.sync_api import expect
from prova_smartcard_acquisto import PAGA, cliente, prepara, tabelle_delle_vendite  # noqa: F401

pytestmark = pytest.mark.area("g4_smartcard_estero")


def prova_preventivo_rifiutato(nav, db, paypal, cliente):  # noqa: F811
    page = nav.page
    db.execute("UPDATE billing_profiles SET country='DE', vat_number='DE123456789' WHERE user_id=%s", (cliente["id"],))
    with nav.controllo(ELENCO, PAGA, "preventivo rifiutato: spiegazione nella stessa pagina e nessun ordine"):
        prepara(page).click()
        expect(page).to_have_url(re.compile(re.escape(ELENCO) + r"\?err="))
        expect(page.get_by_role("alert").filter(has_text="Gli acquisti dall'estero non sono ancora attivi")).to_be_visible()
        assert ordini(db, cliente) == []
