"""Il nuovo lotto a partire dalle pagine «Nuova etichetta»: con una cantina sola e con piu' cantine tra cui scegliere.

Questo file non crea mai un lotto: per l'amministratore senza cantina attiva «Crea un lotto» compare solo se non ce n'e' nessuno.
"""
from __future__ import annotations

import re

import pytest
from aiuti_collaboratore import collega_persona
from aiuti_etichette import NUOVO_LOTTO, entra, testo_pagina
from area_g7_ruoli_b_comuni import INTERNI, chi_entra
from passi_comuni2 import persona
from playwright.sync_api import expect

pytestmark = pytest.mark.area("g7_ruoli_b_senza_lotti")
MASTER, ETICHETTA, LOTTO = "/app/new-wine-master", "/app/new-label", "/app/new-wine"


def altra_cantina_di(db, proprietario) -> dict:
    nome = f"Cantina Seconda {proprietario['codice']}"
    numero = db.execute("INSERT INTO wineries (owner_user_id, name, created_at) VALUES (%s,%s,1) RETURNING id",
                        (proprietario["id"], nome)).fetchone()["id"]
    return {"cantina_id": numero, "nome": nome}


def nuovo_lotto_aperto(page, scelta: int | None) -> None:
    """Il modulo del nuovo lotto, con la cantina gia' scelta oppure ancora da scegliere."""
    coda = rf"\?winery_id={scelta}" if scelta else ""
    expect(page).to_have_url(re.compile(rf"{LOTTO}{coda}$"))
    expect(testo_pagina(page)).to_contain_text(NUOVO_LOTTO)
    expect(page.get_by_label("Cantina", exact=True)).to_have_value(str(scelta or ""))


@pytest.mark.parametrize("quante", ["una-cantina", "piu-cantine"])
@pytest.mark.parametrize("ruolo", INTERNI)
def prova_g7_crea_un_lotto(nav, db, cantina, ruolo, quante):
    page, sola = nav.page, quante == "una-cantina"
    assert db.execute("SELECT count(*) AS n FROM qr_wines").fetchone()["n"] == 0
    seconda = altra_cantina_di(db, cantina)
    if sola:
        account = chi_entra(db, cantina, ruolo)
    else:
        account = persona(db, ruolo)  # l'amministratore senza cantina attiva le ha davanti tutte
        if ruolo != "admin":
            for una in (cantina, seconda):
                collega_persona(db, una, account, crea=True)
    entra(nav, account)
    page.goto(ETICHETTA)
    scelta = cantina["cantina_id"] if sola else None
    with nav.controllo(ETICHETTA, "Crea un lotto", f"{quante}: si apre il nuovo lotto, con la cantina {'già scelta' if sola else 'da scegliere'}", ruolo):
        expect(page.get_by_role("button", name="Crea etichetta", exact=True)).to_be_disabled()
        page.get_by_role("link", name="Crea un lotto", exact=True).click()
        nuovo_lotto_aperto(page, scelta)


def prova_g7_crea_subito_un_lotto_con_due_cantine(nav, db, cantina):
    """Il titolare di due cantine porta nel nuovo lotto quella scelta nella pagina."""
    page, seconda = nav.page, altra_cantina_di(db, cantina)
    entra(nav, cantina)
    page.goto(MASTER)
    page.get_by_label("Cantina", exact=True).select_option(str(seconda["cantina_id"]))
    with nav.controllo(MASTER, "Crea subito un lotto", "il nuovo lotto parte dalla cantina scelta nel menu", "cantina"):
        page.get_by_role("link", name="Crea subito un lotto", exact=True).click()
        nuovo_lotto_aperto(page, seconda["cantina_id"])
