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
from prova_cantina_uscite import CON_USCITA
from strumenti import pulsante_uscita

pytestmark = pytest.mark.area("g4_uscite")
EFFETTO = "sessione chiusa: anche rimettendo il cookie di prima si arriva alla pagina di accesso"


@pytest.fixture(scope="session", autouse=True)
def commissioni(dsn):
    tabella_commissioni(dsn)


def esce_davvero(page, db, account, pulsante, riservata: str) -> None:
    """Preme l'uscita, poi riapre la pagina riservata due volte: senza cookie e con quello usato prima."""
    prima = [c for c in page.context.cookies() if c["name"] == "session_token"]
    assert len(prima) == 1 and sessioni(db, account) == 1
    pulsante.click()
    expect(page).to_have_url(ACCESSO)
    expect(page.get_by_role("button", name="Entra", exact=True)).to_be_visible()
    assert sessioni(db, account) == 0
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
        esce_davvero(page, db, cantina, pulsante_di_uscita(page), partenza)


def prova_esci_dal_primo_vino(nav, db, cantina, prepara):  # noqa: F811
    """Finche' nessun vino e' pubblicato, il cruscotto ha «Esci» al posto di «Logout»."""
    prepara("bozza")
    page = nav.page
    entra(nav, cantina)
    page.goto("/app/dashboard")
    with nav.controllo("/app/dashboard", "Esci", EFFETTO):
        esce_davvero(page, db, cantina, pulsante_uscita(page, "Esci", "main"), "/app/dashboard")


@pytest.mark.parametrize("pagina", PAGINE_ADMIN)
def prova_uscita_dell_amministratore(nav, db, cantina, pagina):
    page, admin, partenza = nav.page, persona(db, "admin"), pagina.replace("…", str(cantina["cantina_id"]))
    entra(nav, admin)
    page.goto(partenza)
    with nav.controllo(pagina, "Logout", EFFETTO, "admin"):
        esce_davvero(page, db, admin, pulsante_uscita(page, "Logout", ".topbar-actions"), partenza)
