"""«Riprendi la grafica AI →» premuto dalla cantina nelle schede dei sette moduli diversi dal vino."""
from __future__ import annotations

import pytest
from ambiente import BASE
from grafica_comuni2 import scegli_grafica
from playwright.sync_api import expect
from prova_comuni2_grafica import PAGINE, RIPRENDI, pagina_pubblicata, pronto, voce  # noqa: F401 - fixture compresa
from prova_marketing import app_con_indirizzo_https, entra  # noqa: F401 - fixture: Marketing vuole un indirizzo https

pytestmark = pytest.mark.area("g4_grafica")


@pytest.mark.parametrize("modulo", [m for m in PAGINE if m != "wine"])
def prova_riprende(nav, db, cantina, request, modulo):
    page = nav.page
    entra(nav, cantina)
    scheda, pagina, slug = pagina_pubblicata(nav, db, cantina, modulo, request)
    page.goto(scheda)
    with nav.controllo(pagina, RIPRENDI, "senza una grafica scelta si parte dalla descrizione", "cantina", f"{voce(modulo)}?resume=1"):
        page.get_by_role("link", name=RIPRENDI, exact=True).click()
        expect(page).to_have_url(f"{BASE}/app/ai/{modulo}?resume=1")
        expect(page.get_by_role("button", name="Salva e genera tre proposte")).to_be_visible()
    scegli_grafica(db, cantina, modulo)
    page.goto(scheda)
    with nav.controllo(pagina, RIPRENDI, "si riapre la grafica scelta, pronta per questa pagina", "cantina", f"{voce(modulo)}?resume=1"):
        page.get_by_role("link", name=RIPRENDI, exact=True).click()
        expect(page).to_have_url(f"{BASE}/app/ai/{modulo}/prova#grafica")
        expect(page.locator("#grafica")).to_contain_text(slug)
