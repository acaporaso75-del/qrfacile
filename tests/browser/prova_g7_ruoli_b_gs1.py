"""Con la stampa GS1 accesa: lingue della pagina aperta dal QR del lotto, guida della retroetichetta e piu' formati da Excel."""
from __future__ import annotations

import io

import pytest
from aiuti_etichette import crea_vino, entra, prepara, testo_pagina  # noqa: F401 - prepara e' una fixture
from ambiente import BASE, VINO
from area_g7_ruoli_b_comuni import COLLEGATI, DEL_VINO, LINGUE, ancora_entrato, chi_entra, selettore_lingua, stesso_vino_in
from openpyxl import load_workbook
from playwright.sync_api import expect
from prova_comuni2_retro import GUIDA, lotto  # noqa: F401 - lotto e' una fixture
from prova_sito_retro import app, immagini_visibili  # noqa: F401 - app e' la fixture con la stampa GS1 accesa
from prova_stampa_gs1 import ean
from strumenti import scarica

pytestmark = pytest.mark.area("g7_ruoli_b_gs1")
FORMATI, SECONDO_VINO = "/app/wine-formats", "Greco di Prova"


@pytest.mark.parametrize("ruolo", COLLEGATI)
def prova_g7_lingue_dal_qr_gs1(nav, db, cantina, lotto, ruolo):  # noqa: F811
    page, account, indirizzo = nav.page, chi_entra(db, cantina, ruolo, lotto["l"]), lotto["url"].removeprefix(BASE)
    entra(nav, account)
    page.goto(indirizzo)
    for sigla, lingua, parola in LINGUE:
        with nav.controllo("/01/…/10/…", sigla, f"stesso vino in {lingua}", ruolo):
            selettore_lingua(page, sigla).click()
            expect(page).to_have_url(f"{BASE}{indirizzo}?lang={lingua}")
            stesso_vino_in(page, lingua, parola, VINO)
    ancora_entrato(nav, db, account)


@pytest.mark.parametrize("ruolo", ["cantina", "business"])
def prova_g7_guida_della_retroetichetta(nav, db, cantina, ruolo):
    page, account = nav.page, chi_entra(db, cantina, ruolo)
    entra(nav, account)
    page.goto(GUIDA)
    with nav.controllo(GUIDA, "Aggiorna anteprima e stima", "prodotto, modello e percorso scelti", ruolo):
        page.get_by_label("Tipo di prodotto").select_option("birra")
        page.get_by_label("Modello grafico").select_option("lineare")
        page.get_by_label("Dove la userai").select_option("su-misura")
        page.get_by_role("button", name="Aggiorna anteprima e stima").click()
        expect(page).to_have_url(f"{BASE}{GUIDA}?bevanda=birra&stile=lineare&percorso=su-misura")
        expect(page.locator("#retro-estimate")).to_have_text("Progetto su misura")
        immagini_visibili(page)
    ancora_entrato(nav, db, account)


@pytest.mark.parametrize("ruolo", DEL_VINO)
def prova_g7_conferma_due_formati(nav, db, cantina, tmp_path, ruolo):
    """Il pulsante dice quanti formati salva: qui due, di due vini diversi."""
    page, vini = nav.page, {nome: crea_vino(db, cantina, nome) for nome in (VINO, SECONDO_VINO)}
    codici = {VINO: ean(cantina["id"]), SECONDO_VINO: ean(5_000_000 + cantina["id"])}
    entra(nav, chi_entra(db, cantina, ruolo))
    page.goto(f"{FORMATI}?winery_id={cantina['cantina_id']}")
    libro = load_workbook(io.BytesIO(scarica(page, page.get_by_role("link", name="Scarica il modello Excel"))[1]))
    righe = {riga[1].value: riga for riga in libro.active.iter_rows(min_row=2) if riga[1].value}
    assert set(righe) == set(vini)
    for nome, riga in righe.items():
        riga[0].value, riga[2].value = codici[nome], 750
    compilato = tmp_path / "due-formati.xlsx"
    libro.save(compilato)
    page.get_by_label("File Excel .xlsx con GTIN, vino, capacità e unità di misura").set_input_files(compilato)
    page.get_by_role("button", name="Vedi anteprima").click()
    expect(testo_pagina(page)).to_contain_text(f"{SECONDO_VINO} · 750 ml · 0{codici[SECONDO_VINO]} · Da importare")
    with nav.controllo(f"{FORMATI}/import", "Conferma 2 formati", "salvati tutti e due, ognuno con il suo vino", ruolo):
        page.get_by_role("button", name="Conferma 2 formati", exact=True).click()
        expect(page.get_by_text("Formati importati.")).to_be_visible()
        salvati = db.execute("SELECT wine_master_id, volume_ml, gtin FROM wine_trade_formats WHERE wine_master_id=ANY(%s)",
                             (list(vini.values()),)).fetchall()
        assert {tuple(r.values()) for r in salvati} == {(vini[nome], 750, "0" + codici[nome]) for nome in vini}
