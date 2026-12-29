"""Bozza condivisa fra due persone di ruoli diversi e percorso completo del biglietto di un'azienda."""
from __future__ import annotations

import re

import prova_moduli2_biglietti
import pytest
from ambiente import BASE
from area_g7_ruoli_a import solo
from biglietti_comuni import ELENCO, SCHEDA, biglietto, crea_biglietto
from moduli2_comuni import entrato
from playwright.sync_api import expect
from prova_biglietti import BOZZA, apri, premi, riempi

pytestmark = pytest.mark.area("g7_ruoli_a_condivisi")
ACCESSO, CONDIVISA = "Salva accesso", "Modifica bozza condivisa"

prova_m2_biglietto_completo = solo(prova_moduli2_biglietti.prova_m2_biglietto_completo, "ruolo", ["business"])


# L'amministratore puo' dare l'accesso ma non riceverlo: business_card_ui.py, colleague_roles.
@pytest.mark.parametrize("ruolo, collega", [
    ("studio", "cantina"), ("collaboratore", "business"), ("business", "studio"), ("admin", "collaboratore")])
def prova_g7_bozza_condivisa(nav, db, ruolo, collega):
    page, altro = nav.page, nav.nuovo_contesto().new_page()
    titolare, ospite = entrato(nav, db, ruolo), entrato(nav, db, collega, altro)
    slug = crea_biglietto(db, titolare)
    altro.goto(ELENCO)
    altro.locator("summary", has_text="Il mio codice collaboratore").click()
    codice = altro.locator("code").inner_text()
    nav.ammetti("status of 422")
    page.goto(f"{ELENCO}/{slug}")
    with nav.controllo(SCHEDA, ACCESSO, "codice sbagliato: accesso negato e messaggio chiaro", ruolo):
        riempi(page, editor_email=ospite["email"], editor_code="0" * 16)
        premi(page, ACCESSO)
        expect(page.get_by_text("Verifica email e codice del collaboratore.")).to_be_visible()
        assert biglietto(db, slug)["editor_user_id"] is None
    page.goto(f"{ELENCO}/{slug}")
    with nav.controllo(SCHEDA, ACCESSO, "email e codice giusti: accesso salvato", ruolo):
        riempi(page, editor_email=ospite["email"], editor_code=codice)
        with page.expect_navigation():
            premi(page, ACCESSO)
        expect(page.locator("[name=editor_email]")).to_have_value(ospite["email"])
        assert biglietto(db, slug)["editor_user_id"] == ospite["id"]
    altro.goto(ELENCO)
    with nav.controllo(ELENCO, CONDIVISA, "si apre la bozza, senza i comandi del titolare", collega):
        apri(altro, CONDIVISA)
        expect(altro).to_have_url(f"{BASE}{ELENCO}/{slug}")
        expect(altro.locator("button")).to_have_text([BOZZA])
    with nav.controllo(SCHEDA, BOZZA, "cambia la bozza, non la pagina pubblicata", collega):
        riempi(altro, first_name="Bea")
        with altro.expect_navigation():
            premi(altro, BOZZA)
        riga = biglietto(db, slug)
        assert (riga["draft"]["first_name"], riga["published"]["first_name"]) == ("Bea", "Ada")
    nav.ammetti("status of 404")
    page.goto(f"{ELENCO}/{slug}")
    with nav.controllo(SCHEDA, ACCESSO, "con l'email vuota l'accesso viene tolto davvero", ruolo):
        riempi(page, editor_email="")
        with page.expect_navigation():
            premi(page, ACCESSO)
        assert biglietto(db, slug)["editor_user_id"] is None
        assert altro.goto(f"{ELENCO}/{slug}").status == 404
        expect(altro.get_by_role("heading", level=1)).to_have_text(re.compile("Pagina non trovata"))
