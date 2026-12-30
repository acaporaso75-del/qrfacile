"""Stampa GS1: misure vere nell'SVG, bozza controllata pagina per pagina, capacità esatte, unità coerenti, modello per un vino."""
from __future__ import annotations

import re
from io import BytesIO
from types import SimpleNamespace
from xml.etree import ElementTree

import pytest
from fastapi import UploadFile
from openpyxl import Workbook, load_workbook
from pypdf import PdfWriter
from test_g4_accesso_vino_nuovo import mondo  # noqa: F401 - fixture condivisa
from test_g5_formati import FORMATI, sito  # noqa: F401 - fixture condivisa

from qrfacile_app import gs1_ui
from qrfacile_app.gs1 import gtin14, workbook_rows
from qrfacile_app.gs1_print import drawing_for, render_asset

EAN = "8031234567894"
URL = f"https://id.example/01/0{EAN}/10/LOT-A"
VUOTA = "vuota"


# ------------------------------------------------------------------ 1. misure dell'SVG


@pytest.mark.parametrize("larga,alta", [(75, 35), (75, 95), (101, 53)])
def test_svg_dichiara_le_misure_dell_etichetta(larga, alta):
    disegno = drawing_for(URL, EAN, "both", larga, alta)
    svg, tipo = render_asset(disegno, "svg", 1, 203)
    radice = ElementTree.fromstring(svg)
    assert tipo == "image/svg+xml"
    assert (radice.get("width"), radice.get("height")) == (f"{larga}mm", f"{alta}mm")
    # Il riquadro interno ha le stesse proporzioni: il disegno riempie l'etichetta senza deformarsi.
    assert [float(n) for n in radice.get("viewBox").split()] == pytest.approx([0, 0, disegno.width, disegno.height])


# ------------------------------------------------------------------ 2. bozza pagina per pagina


def bozza(*pagine):
    libro = PdfWriter()
    for pagina in pagine:
        if pagina == VUOTA:
            libro.add_blank_page(width=200, height=100)
        else:
            url, simboli = pagina
            libro.append(BytesIO(render_asset(drawing_for(url, EAN, simboli, 75, 35), "pdf", 1, 300)[0]))
    uscita = BytesIO()
    libro.write(uscita)
    return uscita.getvalue()


@pytest.fixture
def controlla(monkeypatch):
    monkeypatch.setattr(gs1_ui, "_print_lot", lambda *_: ({"role": "winery"}, {}, URL, EAN))
    monkeypatch.setattr(gs1_ui, "require_csrf", lambda *_: None)

    def fai(pdf):
        html = gs1_ui.check_proof(None, 1, UploadFile(file=BytesIO(pdf)), "").body.decode()
        esiti = re.findall(r"<ul><li>QR GS1 · ([^<]+)</li><li>EAN-13 · ([^<]+)</li></ul>", html)
        return re.findall(r"<h2>(Pagina \d+)</h2>", html), esiti, html
    return fai


def test_ogni_pagina_della_bozza_ha_il_suo_esito(controlla):
    titoli, esiti, _ = controlla(bozza((URL, "both"), (URL + "2", "qr"), (URL, "ean"), VUOTA))
    assert titoli == ["Pagina 1", "Pagina 2", "Pagina 3", "Pagina 4"]
    assert esiti == [("Corretto", "Corretto"), ("Difformità", "Non verificabile"),
                     ("Non verificabile", "Corretto"), ("Non verificabile", "Non verificabile")]


def test_con_una_pagina_sola_la_schermata_resta_com_era(controlla):
    titoli, esiti, html = controlla(bozza((URL, "both")))
    assert titoli == [] and esiti == [("Corretto", "Corretto")]
    assert "<h1>Controllo bozza PDF</h1><ul><li>QR GS1 · Corretto</li>" in html


# ------------------------------------------------------------------ 3 e 4. capacità e unità


def righe_lette(titolo, *righe):
    libro = Workbook()
    libro.active.append(["GTIN", "Nome", titolo, "Unità di misura"])
    for contenuto, unita in righe:
        libro.active.append([EAN, "Prova", contenuto, unita])
    uscita = BytesIO()
    libro.save(uscita)
    return workbook_rows(uscita.getvalue())


@pytest.mark.parametrize("contenuto,unita,attesi", [
    (1.001, "LTR", 1001), ("1,005 l", "", 1005), ("100,10", "CLT", 1001), ("4,999", "l", 4999), ("0,001", "l", 1),
    (0.75, "LTR", 750), (37.5, "cl", 375), ("5000", "MLT", 5000), ("5", "l", 5000), ("750,000", "ml", 750),
])
def test_capacita_valide_lette_al_millilitro(contenuto, unita, attesi):
    riga, = righe_lette("Contenuto netto", (contenuto, unita))
    assert "error" not in riga and riga["volume_ml"] == attesi


@pytest.mark.parametrize("contenuto,unita", [
    ("0,5", "ml"), ("5,001", "l"), ("1,00000000000000001", "l"), ("0", "ml"), ("0,0005", "l"), pytest.param("9" * 400, "ml", id="numero-lunghissimo"),
])
def test_capacita_non_intere_o_fuori_misura_rifiutate(contenuto, unita):
    riga, = righe_lette("Contenuto netto", (contenuto, unita))
    assert riga["error"] == "Capacità non valida."


@pytest.mark.parametrize("titolo,contenuto,unita,attesi", [
    ("Contenuto netto", "75 cl", "CLT", 750), ("Contenuto netto", "750 ml", "", 750), ("Contenuto netto", "750 ml", "Millilitri", 750),
    ("Volume ml", 750, "", 750), ("Volume ml", "750 ml", "MLT", 750), ("Capacità (ml)", 750, "ml", 750),
    ("Contenuto netto", "0,75 l", "lt", 750), ("Contenuto netto", "0,75 lt", "LT.", 750), ("Contenuto netto", "750 ml.", "ml.", 750),
    ("Contenuto netto", "750 ml", "Millilitri (ml)", 750), ("Contenuto netto", "750 ml", "MLT - Millilitri", 750),
    ("Contenuto netto", "0,75", "Lt", 750), ("Contenuto netto", 75, "cl.", 750), ("Contenuto netto", 750, "MLT - Millilitri", 750),
])
def test_unita_uguali_scritte_in_modi_diversi_vanno_bene(titolo, contenuto, unita, attesi):
    riga, = righe_lette(titolo, (contenuto, unita))
    assert "error" not in riga and riga["volume_ml"] == attesi


@pytest.mark.parametrize("titolo,contenuto,unita,punti", [
    ("Contenuto netto", "75 cl", "ml", ("«cl» nel contenuto", "«ml» nella colonna dell’unità")),
    ("Contenuto netto", "0,75 l", "ml.", ("«l» nel contenuto", "«ml.» nella colonna dell’unità")),
    ("Volume ml", 75, "cl", ("«ml» nell’intestazione", "«cl» nella colonna dell’unità")),
    ("Volume ml", "75 cl", "", ("«cl» nel contenuto", "«ml» nell’intestazione")),
])
def test_unita_diverse_nella_stessa_riga_vanno_corrette(titolo, contenuto, unita, punti):
    buona, sbagliata = righe_lette(titolo, ("750 ml", "ml"), (contenuto, unita))
    assert buona["volume_ml"] == 750
    assert sbagliata["line"] == 3 and "volume_ml" not in sbagliata
    for testo in ("Unità di misura diverse", *punti, "Scrivi la stessa unità", "ricarica il file"):
        assert testo in sbagliata["error"]


def test_unita_mancante_o_sconosciuta_come_prima():
    ambigue = [(750, testo) for testo in ("", "kg", "PZ", "BT", "ml/cl", "ml (cl)", "€/l", "6 x ml", "-")]
    for riga in [*righe_lette("Contenuto netto", *ambigue), *righe_lette("Volume ml", (750, "PZ"))]:
        assert riga["error"] == "Unità di misura mancante o non riconosciuta."


@pytest.mark.parametrize("titolo", ["Contenuto netto", "Volume ml"])
@pytest.mark.parametrize("vendita", ["PZ", "pezzi", "BT", "bottiglia", "kg"])
def test_se_il_contenuto_ha_la_sua_unita_quella_di_vendita_si_ignora(titolo, vendita):
    riga, = righe_lette(titolo, ("750 ml", vendita))
    assert "error" not in riga and riga["volume_ml"] == 750


@pytest.mark.parametrize("contenuto", ["750 kg", "750 ml/cl", "750 PZ", "6 x 750 ml", "750 -"])
def test_contenuto_che_non_e_una_capacita_rifiutato(contenuto):
    riga, = righe_lette("Contenuto netto", (contenuto, "ml"))
    assert riga["error"] == "Contenuto non riconosciuto."


# ------------------------------------------------------------------ 5. modello per un solo vino


def modulo_del_modello(html):
    trovato = re.search(r'<form method="get" action="/app/wine-formats/template">(.*?)</form>', html, re.S)
    return trovato and trovato[1]


@pytest.fixture
def pagina(monkeypatch):
    """La pagina dei formati con i vini indicati, senza database."""
    def apre(vini, scelto=0):
        class Finto:
            def __enter__(self): return self
            def __exit__(self, *_): return False
            def cursor(self, **_): return self

        monkeypatch.setattr(gs1_ui, "pg", Finto)
        monkeypatch.setattr(gs1_ui, "_access", lambda *_: {"id": 7, "role": "winery"})
        monkeypatch.setattr(gs1_ui, "_records", lambda *_: (vini, []))
        monkeypatch.setattr(gs1_ui, "csrf_input", lambda _: "")
        richiesta = SimpleNamespace(scope={"app": SimpleNamespace(state=SimpleNamespace(gs1_print=True))})
        return gs1_ui.formats(richiesta, winery_id=4, wine_master_id=scelto).body.decode()
    return apre


def test_il_menu_propone_i_vini_e_ricorda_quello_scelto(pagina):
    html = pagina([{"id": 1, "name": "Greco"}, {"id": 2, "name": "Rosso & <Nero>"}], scelto=2)
    modulo = modulo_del_modello(html)
    assert 'name="winery_id" value="4"' in modulo and 'name="wine_master_id"' in modulo
    assert re.findall(r'<option value="(\d+)"\s*(selected)?\s*>([^<]+)<', modulo) == [
        ("1", "", "Greco"), ("2", "selected", "Rosso &amp; &lt;Nero&gt;")]
    # Il pulsante di sempre scarica tutti i vini, anche arrivando da un vino.
    assert 'href="/app/wine-formats/template?winery_id=4">Scarica il modello Excel</a>' in html


def test_senza_vini_il_menu_non_compare(pagina):
    assert modulo_del_modello(pagina([])) is None


@pytest.mark.integration
def test_un_catalogo_grande_si_scarica_un_vino_alla_volta(sito):  # noqa: F811
    cantina, titolare = sito.mia["id"], sito.mia["titolare"]
    sito.db.execute("""INSERT INTO wines_master (winery_id, name, created_at, updated_at)
                       SELECT %s, 'Vino numero ' || n, 1, 1 FROM generate_series(1, 501) AS n""", (cantina,))
    vino = sito.db.execute("SELECT id FROM wines_master WHERE winery_id=%s AND name='Vino numero 12'", (cantina,)).fetchone()["id"]
    sito.db.execute("INSERT INTO wine_trade_formats (wine_master_id, volume_ml, gtin) VALUES (%s, 750, %s)", (vino, gtin14(EAN)))
    assert f'<option value="{vino}"' in modulo_del_modello(sito.sito(titolare, f"{FORMATI}?winery_id={cantina}").text)
    tutti = sito.sito(titolare, f"{FORMATI}/template?winery_id={cantina}")
    assert tutti.status_code == 303 and "un+vino+alla+volta" in tutti.headers["location"]
    uno = sito.sito(titolare, f"{FORMATI}/template?winery_id={cantina}&wine_master_id={vino}")
    assert uno.status_code == 200
    foglio = load_workbook(BytesIO(uno.content)).active
    assert [tuple(c.value for c in riga) for riga in foglio.iter_rows(min_row=2) if riga[1].value] == [
        (gtin14(EAN), "Vino numero 12", 750, "ml")]
