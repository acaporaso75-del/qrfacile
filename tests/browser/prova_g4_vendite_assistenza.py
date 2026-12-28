"""Pagamento SmartCard in verifica: dal riquadro si raggiunge l'assistenza, senza poter pagare due volte.

PayPal e' finto e locale. Come in prova_moduli2_vendite.py, il nome del database e' simulato.
"""
from __future__ import annotations

import re

import pytest
from ambiente import BASE
from biglietti_comuni import ELENCO
from finto_paypal import (  # noqa: F401 - fixture comprese
    IN_ATTESA,
    chromium,
    ordini,
    paypal,
    su_paypal,
)
from playwright.sync_api import expect
from prova_moduli2_vendite import (  # noqa: F401 - tabelle_delle_vendite prepara il database
    RICOMINCIA,
    cliente,
    conferma,
    pulsante_di,
    tabelle_delle_vendite,
    vendite,
)
from strumenti_moduli import larghezza_in_piu

pytestmark = pytest.mark.area("g4_vendite_assistenza")


@pytest.mark.parametrize("ruolo", ["cantina", "studio", "collaboratore", "admin"])
def prova_g4_assistenza_con_pagamento_in_verifica(nav, db, paypal, ruolo):  # noqa: F811
    page = nav.page
    account = cliente(nav, db, ruolo)
    conferma(page, "social1")
    page.get_by_role("button", name=pulsante_di("social1"), exact=True).click()
    su_paypal(page, "9,90")
    paypal.guasto = "risposta persa"
    page.get_by_role("link", name="Paga ora").click()
    expect(page.get_by_role("alert").filter(has_text=IN_ATTESA)).to_be_visible()
    page.goto(ELENCO)
    ordine, = ordini(db, account)
    riquadro = page.locator("#smartcard")
    expect(riquadro).to_contain_text(f"Stiamo verificando il pagamento dell’ordine {ordine['id']} · SmartCard Individuale.")
    expect(page.get_by_role("button", name=re.compile(f"Paga|{RICOMINCIA}"))).to_have_count(0)
    assert larghezza_in_piu(nav, page) == 0
    with nav.controllo(ELENCO, "Assistenza", "si apre la pagina del supporto; tornando indietro l'ordine è ancora in verifica", ruolo):
        riquadro.get_by_role("link", name="Assistenza", exact=True).click()
        expect(page).to_have_url(f"{BASE}/support")
        expect(page.get_by_role("heading", level=1)).to_have_text("Supporto e assistenza")
        page.go_back()
        expect(riquadro).to_contain_text(f"Stiamo verificando il pagamento dell’ordine {ordine['id']}")
        rimasto, = ordini(db, account)
        assert (rimasto["id"], rimasto["status"]) == (ordine["id"], "pending") and vendite(db, account) == []
        assert len(paypal.di(ordine["id"])["incassi"]) == 1
