"""Nuova etichetta e nuovo lotto per chi segue più cantine: nessuna è scelta di nascosto, e il vino va a quella scelta."""
from __future__ import annotations

import re

import pytest
from aiuti_collaboratore import altra_cantina, collega_persona  # noqa: F401 - altra_cantina e' una fixture
from aiuti_etichette import crea_vino, entra
from passi_comuni2 import INTERNI, persona
from playwright.sync_api import expect

pytestmark = pytest.mark.area("g5_admin_cantina")
MASTER, LOTTO, NOME = "/app/new-wine-master", "/app/new-wine", "Fiano di Prova"


def vini(db, cantina):
    return [r["name"] for r in db.execute("SELECT name FROM wines_master WHERE winery_id=%s", (cantina["cantina_id"],))]


def nello_schermo(page):
    page.wait_for_load_state()  # senza lo stile la larghezza non vale
    larga, visibile = page.evaluate("[document.documentElement.scrollWidth, document.documentElement.clientWidth]")
    assert larga <= visibile, (larga, visibile)


@pytest.mark.parametrize("ruolo", INTERNI)
def prova_g5_cantina_da_scegliere(nav, db, cantina, altra_cantina, ruolo):  # noqa: F811
    page, account = nav.page, persona(db, ruolo)
    if ruolo != "admin":
        for una in (cantina, altra_cantina):
            collega_persona(db, una, account, crea=True)
    entra(nav, account)
    page.goto(MASTER)
    scelta, crea = page.get_by_label("Cantina", exact=True), page.get_by_role("button", name="Crea il vino", exact=True)
    with nav.controllo(MASTER, "Crea il vino", "senza scegliere la cantina il browser ferma l'invio e niente è salvato", ruolo):
        expect(scelta).to_have_value("")
        page.get_by_label("Nome del vino", exact=True).fill(NOME)
        crea.click()
        assert scelta.evaluate("e => e.validity.valueMissing")
        expect(page).to_have_url(re.compile(f"{MASTER}$"))
        assert NOME not in vini(db, cantina) + vini(db, altra_cantina)
        nello_schermo(page)
    with nav.controllo(MASTER, "Crea il vino", "il vino è della cantina scelta, anche nel nuovo lotto", ruolo):
        scelta.select_option(str(altra_cantina["cantina_id"]))
        crea.click()
        expect(page).to_have_url(re.compile(rf"{LOTTO}\?winery_id={altra_cantina['cantina_id']}&"))
        assert NOME in vini(db, altra_cantina) and vini(db, cantina) == []
    page.goto(LOTTO)
    with nav.controllo(LOTTO, "Crea il lotto (usa 1 QR)", "senza scegliere la cantina il browser ferma l'invio", ruolo):
        expect(scelta).to_have_value("")
        page.get_by_role("button", name="Crea il lotto (usa 1 QR)").click()
        assert scelta.evaluate("e => e.validity.valueMissing")
        expect(page).to_have_url(re.compile(f"{LOTTO}$"))
        nello_schermo(page)


def prova_g5_dal_lotto_di_un_altra_cantina(nav, db, cantina, altra_cantina):  # noqa: F811
    """L'amministratore ha scelto una cantina ma apre il nuovo lotto di un'altra: il vino nuovo resta di quella aperta."""
    page, account = nav.page, persona(db, "admin")
    db.execute("UPDATE users SET admin_active_winery_id=%s WHERE id=%s", (cantina["cantina_id"], account["id"]))
    crea_vino(db, altra_cantina)
    entra(nav, account)
    page.goto(f"{LOTTO}?winery_id={altra_cantina['cantina_id']}")
    with nav.controllo(LOTTO, "Aggiungilo qui", "il vino nuovo è proposto per la cantina del lotto", "admin"):
        page.get_by_role("link", name="Aggiungilo qui", exact=True).click()
        expect(page.get_by_label("Cantina", exact=True)).to_have_value(str(altra_cantina["cantina_id"]))
