"""«Logout» ed «Esci» di cantina e amministratore: rimesso il cookie di prima, nessuna pagina riservata si riapre."""
from __future__ import annotations

import re

import pytest
from aiuti_cantina import pulsante_di_uscita, sessioni
from aiuti_etichette import entra, prepara  # noqa: F401 - prepara e' una fixture condivisa
from ambiente import BASE
from passi_comuni2 import ACCESSO, persona, tabella_commissioni
from playwright.sync_api import expect
from prova_admin2_uscita import PAGINE as PAGINE_ADMIN
from prova_admin2_uscita import scritta_uscita
from prova_cantina_uscite import CON_USCITA
from strumenti import pulsante_uscita

pytestmark = pytest.mark.area("g4_uscite")
EFFETTO = "sessione chiusa: anche rimettendo il cookie di prima si arriva alla pagina di accesso"


@pytest.fixture(scope="session", autouse=True)
def commissioni(dsn):
    tabella_commissioni(dsn)


def cookie_di_accesso(page) -> list:
    return [c for c in page.context.cookies() if c["name"] == "session_token"]


def chiusa(page, account, prima: list, riservata: str) -> None:
    """Riapre la pagina riservata due volte: senza cookie e con quello usato prima di uscire."""
    assert len(prima) == 1
    expect(page.get_by_role("button", name="Entra", exact=True)).to_be_visible()
    for cookie in ([], prima):
        if cookie:
            page.context.add_cookies(cookie)
        page.goto(riservata)
        expect(page).to_have_url(re.compile("^" + re.escape(BASE) + r"/login(\?|$)"))
        expect(page.get_by_text(account["email"])).to_have_count(0)


@pytest.mark.parametrize("pagina", list(CON_USCITA))
def prova_uscita_della_cantina(nav, db, cantina, prepara, pagina):  # noqa: F811
    partenza, page = CON_USCITA[pagina].format(**prepara("bozza")), nav.page
    entra(nav, cantina)
    page.goto(partenza)
    with nav.controllo(pagina, "Logout", EFFETTO):
        prima = cookie_di_accesso(page)
        pulsante_di_uscita(page).click()
        expect(page).to_have_url(ACCESSO)
        assert sessioni(db, cantina) == 0
        chiusa(page, cantina, prima, partenza)


def prova_esci_dal_primo_vino(nav, db, cantina, prepara):  # noqa: F811
    """Finche' nessun vino e' pubblicato, il cruscotto ha «Esci» al posto di «Logout»."""
    prepara("bozza")
    page = nav.page
    entra(nav, cantina)
    page.goto("/app/dashboard")
    with nav.controllo("/app/dashboard", "Esci", EFFETTO):
        prima = cookie_di_accesso(page)
        pulsante_uscita(page, "Esci", "main").click()
        expect(page).to_have_url(ACCESSO)
        assert sessioni(db, cantina) == 0
        chiusa(page, cantina, prima, "/app/dashboard")


@pytest.mark.parametrize("pagina", PAGINE_ADMIN)
def prova_uscita_dell_amministratore(nav, db, cantina, pagina):
    page, admin, partenza = nav.page, persona(db, "admin"), pagina.replace("…", str(cantina["cantina_id"]))
    entra(nav, admin)
    page.goto(partenza)
    with nav.controllo(pagina, scritta_uscita(pagina), EFFETTO, "admin"):
        prima = cookie_di_accesso(page)
        pulsante_uscita(page, scritta_uscita(pagina), ".topbar-actions").click()
        expect(page).to_have_url(ACCESSO)
        assert sessioni(db, admin) == 0
        chiusa(page, admin, prima, partenza)
