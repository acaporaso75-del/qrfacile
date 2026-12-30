"""«Aggiorna elenco QR» nella pagina della grafica scelta: un QR pubblicato nel frattempo deve comparire."""
from __future__ import annotations

import pytest
from biglietti_comuni import crea_biglietto
from grafica_comuni2 import scegli_grafica, tabelle_della_grafica
from passi_admin_studio import entra
from passi_comuni2 import persona
from playwright.sync_api import expect

pytestmark = pytest.mark.area("g4_ai_elenco")


@pytest.fixture(scope="session", autouse=True)
def tabelle(dsn):
    tabelle_della_grafica(dsn)


@pytest.mark.parametrize("arrivo", ["", "#grafica"])
def prova_aggiorna_elenco(nav, db, arrivo):
    page, account = nav.page, persona(db, "cantina")
    scegli_grafica(db, account, "vcard")
    entra(nav, account)
    page.goto(f"/app/ai/vcard/prova{arrivo}")
    slug = crea_biglietto(db, account)
    with nav.controllo("/app/ai/vcard/prova", "Aggiorna elenco QR", "compare il biglietto appena pubblicato", "cantina"):
        page.get_by_role("link", name="Aggiorna elenco QR", exact=True).click()
        expect(page.locator("#grafica")).to_contain_text(slug)
