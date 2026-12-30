"""Stampa GS1 nel browser: modello Excel per un vino, unità diverse nel file, bozza pagina per pagina, misure vere dell'SVG."""
from __future__ import annotations

import io

import pytest
import zxingcpp
from aiuti_etichette import crea_vino, entra, prepara  # noqa: F401 - prepara e' una fixture
from ambiente import VINO
from area_g7_ruoli_b_comuni import DEL_VINO, ancora_entrato, chi_entra
from openpyxl import Workbook, load_workbook
from PIL import Image
from playwright.sync_api import expect
from prova_g5_admin_cantina import nello_schermo
from prova_sito_retro import app  # noqa: F401 - avvia l'app con la stampa GS1
from prova_stampa_gs1 import ean, lotto  # noqa: F401 - lotto e' una fixture
from pypdf import PdfReader, PdfWriter
from strumenti import scarica

pytestmark = pytest.mark.area("g14_gs1")
FORMATI, STAMPA, SECONDO = "/app/wine-formats", "/app/wine/…/stampa", "Greco di Prova"
UN_VINO = "Scarica per questo vino"


def vini_nel_modello(contenuto):
    return [riga[1].value for riga in load_workbook(io.BytesIO(contenuto)).active.iter_rows(min_row=2) if riga[1].value]


@pytest.mark.parametrize("ruolo", DEL_VINO)
def prova_g14_modello_per_un_vino(nav, db, cantina, ruolo):
    page, vini = nav.page, {nome: crea_vino(db, cantina, nome) for nome in (VINO, SECONDO)}
    account = chi_entra(db, cantina, ruolo)
    entra(nav, account)
    page.goto(f"{FORMATI}?winery_id={cantina['cantina_id']}&wine_master_id={vini[VINO]}")
    menu = page.get_by_label("Oppure scarica il modello per un solo vino")
    expect(menu).to_have_value(str(vini[VINO]))
    nello_schermo(page)
    with nav.controllo(FORMATI, UN_VINO, "il foglio contiene solo il vino scelto nel menu", ruolo):
        menu.select_option(label=SECONDO)
        nome, contenuto = scarica(page, page.get_by_role("button", name=UN_VINO, exact=True))
        assert nome == "qrfacile-formati-ean.xlsx" and vini_nel_modello(contenuto) == [SECONDO]
    with nav.controllo(FORMATI, "Scarica il modello Excel", "il foglio contiene tutti i vini, anche arrivando da un vino", ruolo):
        _, contenuto = scarica(page, page.get_by_role("link", name="Scarica il modello Excel", exact=True))
        assert sorted(vini_nel_modello(contenuto)) == sorted(vini)
    ancora_entrato(nav, db, account)


def prova_g14_unita_diverse_nel_file(nav, db, cantina, tmp_path):
    page, vino, codice = nav.page, crea_vino(db, cantina), ean(cantina["id"])
    libro = Workbook()
    for riga in (["GTIN", "Descrizione prodotto", "Contenuto netto", "Unità di misura"],
                 [codice, VINO, "1,001", "l"], [codice, VINO, "75 cl", "ml"]):
        libro.active.append(riga)
    libro.save(tmp_path / "unita.xlsx")
    entra(nav, cantina)
    page.goto(FORMATI)
    page.get_by_label("File Excel .xlsx con GTIN, vino, capacità e unità di misura").set_input_files(tmp_path / "unita.xlsx")
    with nav.controllo(FORMATI, "Vedi anteprima", "dice quale riga ha due unità diverse e come correggerla"):
        page.get_by_role("button", name="Vedi anteprima").click()
        riga = page.locator("main li", has_text="Riga 3")
        expect(riga).to_contain_text("«cl» nel contenuto, «ml» nella colonna dell’unità")
        expect(riga).to_contain_text("Scrivi la stessa unità")
        expect(page.locator("main li", has_text="Riga 2")).to_contain_text("1001 ml")
        nello_schermo(page)
    with nav.controllo(f"{FORMATI}/import", "Conferma 1 formati", "salva solo la riga giusta, con la capacità esatta"):
        page.get_by_role("button", name="Conferma 1 formati", exact=True).click()
        expect(page.get_by_text("Formati importati.")).to_be_visible()
        righe = db.execute("SELECT volume_ml, gtin FROM wine_trade_formats WHERE wine_master_id=%s", (vino,)).fetchall()
        assert [tuple(r.values()) for r in righe] == [(1001, "0" + codice)]


def prova_g14_bozza_pagina_per_pagina(nav, cantina, lotto):  # noqa: F811
    page = nav.page
    entra(nav, cantina)
    page.goto(lotto["stampa"])
    _, giusta = scarica(page, page.get_by_role("button", name="PDF", exact=True))
    page.goto(f"/app/wine/{lotto['w']}/export")
    _, altra = scarica(page, page.get_by_role("link", name="Scarica PDF per la tipografia"))
    insieme = PdfWriter()
    insieme.append(io.BytesIO(giusta))
    insieme.add_blank_page(width=200, height=100)
    insieme.add_page(PdfReader(io.BytesIO(altra)).pages[0])
    file = io.BytesIO()
    insieme.write(file)

    def controlla_bozza(contenuto):
        page.goto(lotto["stampa"])
        page.get_by_label("Bozza PDF").set_input_files({"name": "bozza.pdf", "mimeType": "application/pdf", "buffer": contenuto})
        page.get_by_role("button", name="Controlla QR ed EAN").click()
        expect(page.get_by_role("heading", name="Controllo bozza PDF")).to_be_visible()

    with nav.controllo(STAMPA, "Controlla QR ed EAN", "tre pagine: ognuna ha il suo esito"):
        controlla_bozza(file.getvalue())
        expect(page.locator("main h2")).to_have_text(["Pagina 1", "Pagina 2", "Pagina 3"])
        expect(page.locator("main li")).to_have_text([
            "QR GS1 · Corretto", "EAN-13 · Corretto", "QR GS1 · Non verificabile", "EAN-13 · Non verificabile",
            "QR GS1 · Difformità", "EAN-13 · Non verificabile"])
        nello_schermo(page)
    with nav.controllo(STAMPA, "Controlla QR ed EAN", "una pagina: esito senza numero di pagina"):
        controlla_bozza(giusta)
        expect(page.locator("main li")).to_have_text(["QR GS1 · Corretto", "EAN-13 · Corretto"])
        expect(page.locator("main h2")).to_have_count(0)


def prova_g14_svg_a_misura(nav, cantina, lotto):  # noqa: F811
    page = nav.page
    entra(nav, cantina)
    page.goto(lotto["stampa"])
    with nav.controllo(STAMPA, "SVG", "misura vera di 75 × 35 mm, QR ed EAN leggibili"):
        _, svg = scarica(page, page.get_by_role("button", name="SVG", exact=True))
        foglio = nav.browser.new_page(viewport={"width": 1300, "height": 700})
        try:
            foglio.set_content(f"<body style='margin:20px;background:#fff'>{svg[svg.index(b'<svg'):].decode()}</body>")
            disegno = foglio.locator("svg")
            misure = disegno.evaluate("e => { const r = e.getBoundingClientRect(); return [r.width, r.height]; }")
            assert [m * 25.4 / 96 for m in misure] == pytest.approx([75, 35], abs=0.1)
            disegno.evaluate("e => { e.style.width = '300mm'; e.style.height = '140mm'; }")
            foto = Image.open(io.BytesIO(disegno.screenshot())).convert("RGB")
        finally:
            foglio.close()
        assert {c.text for c in zxingcpp.read_barcodes(foto)} == {lotto["url"], lotto["ean"]}
