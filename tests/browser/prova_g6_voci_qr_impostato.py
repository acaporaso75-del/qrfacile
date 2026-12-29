"""QR Link con l'indirizzo pubblico impostato e diverso da quello della pagina: l'«Indirizzo del QR» usa quello impostato."""
from __future__ import annotations

import pytest
from ambiente import SITO_FINTO
from area_g6_qr import ammetti_sito, avvio_con, browser_con
from moduli2_comuni import entrato
from playwright.sync_api import expect
from prova_moduli2_link_esterno import PUBBLICO, SCHEDA, crea
from strumenti_moduli import larghezza_in_piu, riga

pytestmark = pytest.mark.area("g6_voci_qr_impostato")
IMPOSTATO = "http://qr.example.test"


@pytest.fixture(scope="session", autouse=True)
def avviata():
    with avvio_con(IMPOSTATO) as comandi:
        yield comandi


@pytest.fixture(scope="session")
def chromium(sito_finto):
    with browser_con(IMPOSTATO) as browser:
        yield browser


@pytest.mark.parametrize("ruolo", ["cantina", "admin", "studio", "collaboratore"])
def prova_indirizzo_impostato(nav, db, avviata, ruolo):
    page = nav.page
    assert len(avviata) == 1, "l'app deve essere partita con l'altro indirizzo pubblico"
    ammetti_sito(nav, IMPOSTATO)
    entrato(nav, db, ruolo)
    indirizzo = f"{IMPOSTATO}/d/{riga(db, crea(page))['slug']}"
    assert larghezza_in_piu(nav, page) == 0
    with nav.controllo(SCHEDA, indirizzo, "dall'indirizzo impostato si apre la destinazione in un'altra scheda", ruolo, PUBBLICO):
        with nav.contesto.expect_page() as nuova:
            page.locator("main .note").get_by_role("link", name=indirizzo, exact=True).click()
        expect(nuova.value).to_have_url(f"{SITO_FINTO}/estate")
        expect(nuova.value.get_by_role("heading", level=1)).to_have_text("Listino /estate")
    # La pagina e' dell'app all'indirizzo solito, il link no: solo la configurazione puo' averlo scritto.
    assert (nav.clic[-1]["sito"], nav.clic[-1]["dominio"]) == ("", "qr.example.test")
