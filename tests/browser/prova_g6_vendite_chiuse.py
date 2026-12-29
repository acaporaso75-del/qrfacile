"""Vendite online non configurate: al posto di «Paga» c'è il motivo, e il suo collegamento porta all'assistenza."""
from __future__ import annotations

import pytest
from ambiente import BASE
from finto_paypal import ordini
from passi_admin_studio import entra
from playwright.sync_api import expect
from prova_g5_link_spento import account_di, interruttore, tabelle  # noqa: F401 - fixture comprese
from sito import controlla_contenuto
from strumenti_moduli import larghezza_in_piu

pytestmark = pytest.mark.area("g6_vendite_chiuse")
ASSISTENZA = "scrivi all’assistenza"


@pytest.mark.parametrize("ruolo", ["cantina", "studio", "collaboratore", "business", "admin"])
def prova_g6_motivo_con_assistenza(nav, db, cantina, interruttore, ruolo):  # noqa: F811
    interruttore(True)
    page, account = nav.page, account_di(db, ruolo, cantina)
    entra(nav, account)
    for pagina, zona in (("/app/billing", page.locator("main .billingPack").filter(has_text="QR Link 10")),
                         ("/app/piani?sku=menu", page.locator("#riepilogo"))):
        page.goto(pagina)
        expect(zona).to_contain_text("L’acquisto online ora non è disponibile")
        expect(zona.get_by_role("button")).to_have_count(0)
        assert larghezza_in_piu(nav, page) == 0
        with nav.controllo(pagina.split("?")[0], ASSISTENZA, "si apre l'assistenza", ruolo, "/support"):
            zona.get_by_role("link", name=ASSISTENZA, exact=True).click()
            expect(page).to_have_url(f"{BASE}/support")
            controlla_contenuto(page, "/support")
    assert ordini(db, account) == []
