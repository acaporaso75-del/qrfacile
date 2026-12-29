"""Cruscotto: «Nuovo lotto» dell'amministratore e i consigli del riquadro «Step consigliato» che mancavano, ruolo per ruolo."""
from __future__ import annotations

import re

import pytest
from aiuti_collaboratore import affida, collega_persona
from aiuti_etichette import CONTROLLO, CRUSCOTTO, NUOVO_LOTTO, NUOVO_VINO, entra, prepara, testo_pagina  # noqa: F401 - prepara e' una fixture
from passi_comuni2 import persona
from playwright.sync_api import expect

pytestmark = pytest.mark.area("g7_ruoli_c_cruscotto")
CASA = "/app/dashboard"
ESTERNI = ("studio", "collaboratore")


@pytest.fixture
def al_cruscotto(nav, db, cantina, prepara):  # noqa: F811
    """Chi ha il ruolo scelto, gia' entrato, con la cantina nello stato scelto; studio e collaboratore possono creare."""
    def fai(ruolo: str, stato: str) -> dict:
        dati = prepara(stato)
        account = cantina if ruolo == "cantina" else persona(db, ruolo)
        if ruolo == "admin":
            db.execute("UPDATE users SET admin_active_winery_id=%s WHERE id=%s", (cantina["cantina_id"], account["id"]))
        elif ruolo in ESTERNI:
            collega_persona(db, cantina, account, crea=True)
            if dati:
                affida(db, dati["l"], account)
        entra(nav, account)
        return dati
    return fai


@pytest.mark.parametrize("zona", [".dashboardHeroActions", ".dashboardToolbarActions"])
def prova_g7c_nuovo_lotto_dell_amministratore(nav, al_cruscotto, zona):
    page = nav.page
    al_cruscotto("admin", "bozza")
    page.goto(CASA)
    with nav.controllo(CASA, "Nuovo lotto", f"{zona}: si apre il nuovo lotto della cantina attiva", "admin"):
        page.locator(zona).get_by_role("link", name="Nuovo lotto", exact=True).click()
        expect(page).to_have_url(re.compile("/app/new-wine$"))
        expect(testo_pagina(page)).to_contain_text(NUOVO_LOTTO)


# (ruolo, stato della cantina, pagina, consiglio, arrivo, testo della pagina di arrivo)
CONSIGLI = [
    *((r, "foto", CASA, "Anteprima", "/app/wine/{w}/review", CONTROLLO) for r in ESTERNI),
    *((r, "pubblicato", CASA, "Crea un nuovo lotto", "/app/new-wine", NUOVO_LOTTO) for r in ESTERNI),
    *((r, "vuoto", CASA, "Nuova etichetta", "/app/new-wine-master", NUOVO_VINO) for r in (*ESTERNI, "admin")),
    ("cantina", "vuoto", f"{CASA}?view=full", "Nuova etichetta", "/app/new-wine-master", NUOVO_VINO),
    ("admin", "bozza", f"{CASA}?q=inesistente", "Vedi tutti i vini", CASA, CRUSCOTTO),
]


@pytest.mark.parametrize("ruolo, stato, pagina, consiglio, arrivo, testo", CONSIGLI, ids=[f"{c[0]}-{c[3].replace(' ', '-')}" for c in CONSIGLI])
def prova_g7c_consiglio(nav, al_cruscotto, ruolo, stato, pagina, consiglio, arrivo, testo):
    page = nav.page
    arrivo = arrivo.format(**al_cruscotto(ruolo, stato))
    page.goto(pagina)
    riquadro = page.locator(".dashboardNextStep")
    with nav.controllo(CASA, consiglio, f"consiglio per questo stato: si apre {arrivo}", ruolo, "{next_href}"):
        expect(riquadro.locator("b")).to_have_text(consiglio)
        riquadro.get_by_role("link", name=consiglio, exact=True).click()
        expect(page).to_have_url(re.compile(re.escape(arrivo) + "$"))
        expect(testo_pagina(page)).to_contain_text(testo, use_inner_text=True, ignore_case=True)
