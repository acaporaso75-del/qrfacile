"""Grafiche AI come le vede un cliente: dallo stile scelto alla conferma, e ritorno per cambiarlo.

Il riconoscimento dell'ambiente e' sostituito (avvio_g4_ai): gli stili proposti sono finti e fissi.
"""
from __future__ import annotations

import pytest
from ambiente import BASE
from area_g4_ai import SCEGLI, STILI, bozze
from grafica_comuni2 import tabelle_della_grafica
from passi_admin_studio import entra
from passi_comuni2 import RUOLI, persona
from playwright.sync_api import expect
from strumenti_moduli import compila

pytestmark = pytest.mark.area("g4_ai_cliente")
BOZZA, SCELTA = "/app/ai/link", "/app/ai/link/prova"
CONTINUA = "Continua al QR →"


@pytest.fixture(scope="session", autouse=True)
def tabelle(dsn):
    tabelle_della_grafica(dsn)


@pytest.mark.parametrize("numero", range(3), ids=STILI)
@pytest.mark.parametrize("ruolo", RUOLI)
def prova_dallo_stile_alla_conferma(nav, db, ruolo, numero):
    page, account = nav.page, persona(db, ruolo)
    salva, altra = f"Salva e continua con {STILI[numero]}", (numero + 1) % 3
    entra(nav, account)
    page.goto(f"{BOZZA}?choose={numero}")
    compila(page, {"company": "Bottega Prova", "brief": "Oggetti per la casa fatti a mano"})
    with nav.controllo(BOZZA, salva, "bozza salvata con lo stile scelto, pronta da confermare", ruolo):
        page.get_by_role("button", name=salva, exact=True).click()
        expect(page).to_have_url(BASE + SCELTA)
        expect(page.get_by_role("heading", level=1)).to_have_text("Conferma grafica")
        expect(page.locator("#grafica")).to_contain_text("Bottega Prova")
        unica, = bozze(db, account)
        assert (unica["action"], unica["selected"], unica["prompt"]["company"]) == ("approve_preview", numero, "Bottega Prova")
    with nav.controllo(SCELTA, "Cambia grafica", "si torna alle tre proposte", ruolo):
        page.get_by_role("link", name="Cambia grafica", exact=True).click()
        expect(page).to_have_url(f"{BASE}{BOZZA}#proposte")
        expect(page.locator("#proposte")).to_be_in_viewport()
        expect(page.locator(".concept")).to_have_count(3)
    with nav.controllo(BOZZA, SCEGLI, "si personalizza un'altra proposta", ruolo):
        page.get_by_role("link", name=SCEGLI, exact=True).nth(altra).click()
        expect(page).to_have_url(f"{BASE}{SCELTA}?choice={altra}#choice")
        expect(page.get_by_role("heading", level=1)).to_have_text("Personalizza la grafica")
    compila(page, {"title": "Catalogo nuovo"})
    with nav.controllo(SCELTA, CONTINUA, "la nuova scelta e il titolo sono salvati", ruolo):
        page.get_by_role("button", name=CONTINUA, exact=True).click()
        expect(page).to_have_url(BASE + SCELTA)
        expect(page.get_by_role("heading", level=1)).to_have_text("Conferma grafica")
        ultima = bozze(db, account)[-1]
        assert (ultima["action"], ultima["selected"], ultima["prompt"]["title"]) == ("approve_preview", altra, "Catalogo nuovo")
    with nav.controllo(SCELTA, "← Link", "si torna alla bozza del modulo", ruolo):
        page.get_by_role("link", name="← Link", exact=True).click()
        expect(page).to_have_url(BASE + BOZZA)
        expect(page.get_by_role("heading", name="Scegli la grafica", exact=True)).to_be_visible()
