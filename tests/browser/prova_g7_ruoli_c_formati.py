"""«Apri Formati ed EAN» e «Gestisci i tuoi formati ed EAN» premuti dai ruoli che mancavano, con la stampa GS1 accesa."""
from __future__ import annotations

import pytest
from aiuti_collaboratore import collega_persona
from aiuti_etichette import entra
from ambiente import BASE
from passi_comuni2 import persona
from playwright.sync_api import expect
from prova_g5_formati import FORMATI, formati_di, titolo
from prova_sito_retro import RETRO, app  # noqa: F401 - avvia l'app con la stampa GS1

pytestmark = pytest.mark.area("g7_ruoli_c_formati")
APRI, GESTISCI = "Apri Formati ed EAN", "Gestisci i tuoi formati ed EAN"


@pytest.mark.parametrize("ruolo", ["studio", "collaboratore"])
def prova_g7c_dalla_guida_ai_formati_di_una_cantina(nav, db, cantina, ruolo):
    page, account = nav.page, persona(db, ruolo)
    collega_persona(db, cantina, account, crea=True)
    entra(nav, account)
    page.goto("/guide")
    with nav.controllo("/guide", APRI, "si sceglie la cantina collegata e si aprono i suoi formati", ruolo):
        page.get_by_role("link", name=APRI, exact=True).click()
        expect(page).to_have_url(BASE + FORMATI)
        titolo(page, "Scegli la cantina")
        expect(page.locator("main").get_by_role("link", name=cantina["nome"], exact=True)).to_be_visible()
    page.locator("main").get_by_role("link", name=cantina["nome"], exact=True).click()
    formati_di(page, cantina)


def prova_g7c_dalla_guida_ai_formati_della_cantina_attiva(nav, db, cantina):
    page, admin = nav.page, persona(db, "admin")
    db.execute("UPDATE users SET admin_active_winery_id=%s WHERE id=%s", (cantina["cantina_id"], admin["id"]))
    entra(nav, admin)
    page.goto("/guide")
    with nav.controllo("/guide", APRI, "si aprono i formati della cantina attiva", "admin"):
        page.get_by_role("link", name=APRI, exact=True).click()
        expect(page).to_have_url(BASE + FORMATI)
        formati_di(page, cantina)


def prova_g7c_dalla_retroetichetta_ai_propri_formati(nav, cantina):
    page = nav.page
    entra(nav, cantina)
    page.goto(RETRO)
    with nav.controllo(RETRO, GESTISCI, "si aprono i formati della propria cantina"):
        page.get_by_role("link", name=GESTISCI, exact=True).click()
        expect(page).to_have_url(BASE + FORMATI)
        formati_di(page, cantina)
