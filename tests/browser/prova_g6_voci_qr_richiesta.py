"""QR Link senza indirizzo pubblico impostato: l'«Indirizzo del QR» segue quello con cui si apre la pagina."""
from __future__ import annotations

import re

import pytest
from ambiente import BASE, SITO_FINTO
from area_g6_qr import ammetti_sito, avvio_con, browser_con
from moduli2_comuni import entrato
from playwright.sync_api import expect
from prova_g4_link_senza_indirizzo import DALLA_RICHIESTA
from prova_moduli2_link_esterno import SCHEDA, crea
from strumenti_moduli import larghezza_in_piu, riga

pytestmark = pytest.mark.area("g6_voci_qr_richiesta")
ALTRO = "http://altro.example.test"


@pytest.fixture(scope="session", autouse=True)
def avviata():
    with avvio_con("") as comandi:
        yield comandi


@pytest.fixture(scope="session")
def chromium(sito_finto):
    with browser_con(ALTRO) as browser:
        yield browser


@pytest.mark.parametrize("ruolo", ["cantina", "admin", "studio", "collaboratore"])
def prova_indirizzo_della_richiesta(nav, db, avviata, ruolo):
    page = nav.page
    assert len(avviata) == 1, "l'app deve essere partita senza indirizzo pubblico"
    ammetti_sito(nav, ALTRO)
    account = entrato(nav, db, ruolo)
    numero = crea(page)
    slug = riga(db, numero)["slug"]
    page.goto(f"{ALTRO}/login")
    page.get_by_label("Email", exact=True).fill(account["email"])
    page.get_by_label("Password", exact=True).fill(account["parola"])
    page.get_by_role("button", name="Entra", exact=True).click()
    expect(page).to_have_url(re.compile(f"^{re.escape(ALTRO)}/(app|studio|admin)"))
    # Stesso QR e stessa app: cambia solo l'indirizzo con cui si apre la pagina, e il link lo segue.
    for sito, dominio in ((BASE, ""), (ALTRO, "altro.example.test")):
        page.goto(f"{sito}/app/external/{numero}")
        assert larghezza_in_piu(nav, page) == 0
        indirizzo = f"{sito}/d/{slug}"
        with nav.controllo(SCHEDA, indirizzo, "si apre la destinazione in un'altra scheda", ruolo, DALLA_RICHIESTA):
            with nav.contesto.expect_page() as nuova:
                page.locator("main .note").get_by_role("link", name=indirizzo, exact=True).click()
            expect(nuova.value).to_have_url(f"{SITO_FINTO}/estate")
            expect(nuova.value.get_by_role("heading", level=1)).to_have_text("Listino /estate")
        assert (nav.clic[-1]["sito"], nav.clic[-1]["dominio"]) == (dominio, dominio)
        nuova.value.close()
