from io import BytesIO

import pytest
from openpyxl import Workbook
from pypdf import PdfReader

from qrfacile_app.gs1 import digital_link, gtin14, match_workbook, workbook_rows
from qrfacile_app.gs1_print import crossed_codes, drawing_for, proof_status, render_asset


EAN = "8031234567894"
BASE = "https://id.example"
URL = f"{BASE}/01/0{EAN}/10/LOT-A"


def test_gs1_uri_preserves_gtin_and_escapes_lot():
    assert gtin14("09520123456788") == "09520123456788"
    assert gtin14("9520123456788") == "09520123456788"
    assert digital_link(BASE, EAN, "L001/7?") == f"{BASE}/01/0{EAN}/10/L001%2F7%3F"
    for value in ("../AB", "LOT 1", "", "a" * 21):
        with pytest.raises(ValueError):
            digital_link(BASE, EAN, value)
    with pytest.raises(ValueError, match="controllo"):
        gtin14("8031234567891")


def test_codifico_preview_keeps_zeroes_and_reports_conflicts():
    book = Workbook()
    sheet = book.active
    sheet.append(["GTIN", "Descrizione prodotto", "Contenuto netto", "Unità di misura"])
    sheet.append(["09520123456788", "Falanghina", "0,75", "LTR"])
    sheet.append([9520123456788, "Sconosciuto", 750, "MLT"])
    sheet["A3"].number_format = "00000000000000"
    sheet.append([9520123456788, "Formato perso", 750, "MLT"])
    sheet.append([EAN, "Ambiguo", 750, "MLT"])
    output = BytesIO()
    book.save(output)
    rows = workbook_rows(output.getvalue())
    masters = [{"id": 1, "name": "Falanghina"}, {"id": 2, "name": "Ambiguo"},
               {"id": 3, "name": "Ambiguo"}]
    existing = [{"wine_master_id": 1, "volume_ml": 750, "gtin": "09520123456788"}]
    result = match_workbook(rows, masters, existing)
    assert result[0]["unchanged"] is True
    assert result[0]["gtin"] == "09520123456788"
    assert result[1]["gtin"] == "09520123456788" and result[1]["error"]
    assert "testo" in result[2]["error"]
    assert "univoco" in result[3]["error"]


def test_conflicting_new_matches_are_not_importable():
    masters = [{"id": 1, "name": "Falanghina"}]
    rows = [{"line": i, "name": "Falanghina", "volume_ml": 750, "gtin": code}
            for i, code in enumerate(("09520123456788", gtin14(EAN)), 2)]
    assert all(row.get("error") for row in match_workbook(rows, masters, []))


def test_pdf_is_dimensioned_vector_and_both_symbols_decode():
    label = drawing_for(URL, EAN, "both", 75, 35)
    pdf, content_type = render_asset(label, "pdf", 2, 300)
    reader = PdfReader(BytesIO(pdf))
    assert content_type == "application/pdf"
    assert len(reader.pages) == 2
    assert float(reader.pages[0].mediabox.width) == pytest.approx(75 / 25.4 * 72, abs=.01)
    assert float(reader.pages[0].mediabox.height) == pytest.approx(35 / 25.4 * 72, abs=.01)
    found = crossed_codes(pdf)
    assert found == {"qr": {URL}, "ean": {EAN}}
    assert proof_status(found, {"qr": URL + "2", "ean": EAN}) == {"qr": "Difformità", "ean": "Corretto"}
    assert proof_status({"qr": set(), "ean": {EAN}}, {"qr": URL, "ean": None}) == {
        "qr": "Non verificabile", "ean": "Non verificabile",
    }


@pytest.mark.parametrize("dpi", [203, 300])
def test_zpl_does_not_interpret_qr_contents_as_commands(dpi):
    label = drawing_for(URL, EAN, "both", 75, 35)
    zpl, _ = render_asset(label, "zpl", 12, dpi)
    assert zpl.startswith(b"^XA^PW")
    assert b"^GFA," in zpl and b"^PQ12^XZ" in zpl
    assert URL.encode() not in zpl
    with pytest.raises(ValueError, match="piccolo"):
        drawing_for(URL, EAN, "both", 20, 20)


def test_save_profile_uses_application_database_row_shape(monkeypatch):
    from contextlib import nullcontext
    from types import SimpleNamespace
    from qrfacile_app import gs1_ui

    cursor = SimpleNamespace(execute=lambda *args: None, fetchone=lambda: {"id": 33})
    connection = SimpleNamespace(cursor=lambda: nullcontext(cursor))
    monkeypatch.setattr(gs1_ui, "pg", lambda: nullcontext(connection))
    monkeypatch.setattr(gs1_ui, "_print_lot", lambda *args: ({"role": "winery"}, {"winery_id": 4}, "", None))
    monkeypatch.setattr(gs1_ui, "require_csrf", lambda *args: None)
    response = gs1_ui.save_profile(None, 2, "Rotolo", 75, 35, 203, "")
    assert response.headers["location"] == "/app/wine/2/stampa?profile=33"
