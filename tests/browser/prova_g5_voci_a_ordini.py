"""Pagina d'errore di un acquisto SmartCard già avviato: «Vai ai tuoi ordini» apre gli ordini."""
from __future__ import annotations

import pytest
from ambiente import BASE
from finto_paypal import chromium, ordini, paypal, su_paypal  # noqa: F401
from playwright.sync_api import expect
from prova_smartcard_acquisto import IN_CORSO, cliente, prepara, tabelle_delle_vendite  # noqa: F401
from strumenti_moduli import larghezza_in_piu

pytestmark = pytest.mark.area("g5_voci_a_ordini")


def prova_dall_errore_agli_ordini(nav, db, paypal, cliente):  # noqa: F811
    prima, seconda = nav.page, nav.contesto.new_page()
    pulsante, altro = prepara(prima), prepara(seconda)
    pulsante.click()
    su_paypal(prima, "9,90")
    nav.ammetti("status of 409")
    # Il secondo acquisto sta dentro il controllo: la risposta 409 dimostra che la pagina premuta e' quella d'errore.
    with nav.controllo("/paypal/start", "Vai ai tuoi ordini", "si apre la pagina con l'unico ordine avviato"):
        altro.click()
        expect(seconda.get_by_text(IN_CORSO)).to_be_visible()
        assert larghezza_in_piu(nav, seconda) == 0
        seconda.get_by_role("link", name="Vai ai tuoi ordini", exact=True).click()
        expect(seconda).to_have_url(f"{BASE}/app/billing")
        expect(seconda.get_by_role("heading", name="Crediti e acquisti", exact=True).first).to_be_visible()
        expect(seconda.locator(".billingOrderRow")).to_have_count(1)
        assert [o["status"] for o in ordini(db, cliente)] == ["pending"]
