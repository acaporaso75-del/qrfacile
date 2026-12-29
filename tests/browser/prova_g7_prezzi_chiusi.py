"""Vendite online chiuse: nei prezzi nessuno trova un pulsante che il pagamento rifiuterebbe."""
from __future__ import annotations

import pytest
from ambiente import BASE
from area_g7_prezzi_testi import A_PREVENTIVO, ARRIVO_PREVENTIVO, ASSISTENZA, AZIENDA, CHIUSO, PACCHETTI, PREVENTIVO
from passi_admin_studio import entra
from playwright.sync_api import expect
from prova_g5_link_spento import account_di, tabelle  # noqa: F401 - fixture comprese
from sito import controlla_contenuto
from strumenti_moduli import larghezza_in_piu

pytestmark = pytest.mark.area("g7_prezzi_chiusi")
MOTIVI = {"visitatore": CHIUSO, "cantina": CHIUSO, "business": AZIENDA, **dict.fromkeys(A_PREVENTIVO, PREVENTIVO)}


@pytest.mark.parametrize("ruolo", MOTIVI)
def prova_g7_prezzi_a_vendite_chiuse(nav, db, cantina, ruolo):
    page, elemento = nav.page, PREVENTIVO if ruolo in A_PREVENTIVO else ASSISTENZA
    if ruolo != "visitatore":
        entra(nav, account_di(db, ruolo, cantina))
    page.goto("/pricing")
    schede = page.locator(".priceCard")
    expect(schede.filter(has_text=MOTIVI[ruolo])).to_have_count(3)
    expect(schede.locator("form, button")).to_have_count(0)
    assert larghezza_in_piu(nav, page) == 0
    for numero, pacchetto in enumerate(PACCHETTI):
        arrivo = ARRIVO_PREVENTIVO if ruolo in A_PREVENTIVO else f"/support?subject={pacchetto}"
        with nav.controllo("/pricing", elemento, f"vendite chiuse, scheda {pacchetto}: il motivo è scritto e si apre l'assistenza", ruolo, arrivo):
            page.goto("/pricing")
            schede.nth(numero).get_by_role("link", name=elemento, exact=True).click()
            expect(page).to_have_url(BASE + arrivo)
            controlla_contenuto(page, "/support")
    assert db.execute("SELECT count(*) AS n FROM orders").fetchone()["n"] == 0
