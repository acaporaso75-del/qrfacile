from datetime import timedelta
from io import BytesIO

import pytest
from pypdf import PdfReader

from qrfacile_app import retro_label
from qrfacile_app.gs1_print import crossed_codes, render_asset
from qrfacile_app.retro_ui import SAMPLE, SAMPLE_EAN, SAMPLE_URL, _hardware, _quote


@pytest.mark.parametrize("style", retro_label.STYLES.values(), ids=lambda style: style.name)
def test_retro_proof_is_real_size_and_preserves_codes(style):
    drawing = retro_label.back_label(SAMPLE, SAMPLE_URL, SAMPLE_EAN, style)
    pdf, mime = render_asset(drawing, "pdf", 1, 203)
    assert mime == "application/pdf"
    page = PdfReader(BytesIO(pdf)).pages[0]
    assert float(page.mediabox.width) == pytest.approx(75 * 72 / 25.4, abs=.001)
    assert float(page.mediabox.height) == pytest.approx(95 * 72 / 25.4, abs=.001)
    assert "BOZZA" in page.extract_text()
    assert crossed_codes(pdf) == {"qr": {SAMPLE_URL}, "ean": {SAMPLE_EAN}}


def test_only_qr_when_lot_has_no_ean13():
    drawing = retro_label.back_label(SAMPLE, SAMPLE_URL, None, retro_label.STYLES["avorio"])
    pdf, _ = render_asset(drawing, "pdf", 1, 203)
    assert crossed_codes(pdf) == {"qr": {SAMPLE_URL}, "ean": set()}


def test_expired_price_disappears_but_quote_and_partner_links_remain(monkeypatch):
    monkeypatch.setattr(retro_label, "today_in_italy", lambda: retro_label.RATES_FROM)
    assert _quote("gdo")[1] == "€ 89–149"
    assert "545,50" in _hardware()
    monkeypatch.setattr(retro_label, "today_in_italy", lambda: retro_label.RATES_UNTIL + timedelta(days=1))
    assert _quote("gdo")[1] == "Su preventivo"
    html = _hardware()
    assert "545,50" not in html
    assert all(printer.url in html for printer in retro_label.PRINTERS)


@pytest.mark.parametrize("kind, product", [
    ("liquori", "Liquore di esempio"),
    ("birra", "Birra di esempio"),
    ("analcoliche", "Bibita di esempio"),
])
def test_beverage_demos_render_own_artwork(kind, product):
    from qrfacile_app.retro_ui import _configurator, guide_artwork

    html = _configurator(None, "lineare", "base", beverage=kind).body.decode()
    assert "Anteprima con dati dimostrativi" in html
    assert "Consulta il regolamento europeo" in html
    assert "Scarica bozza PDF" not in html
    assert f"bevanda={kind}" in html
    svg = guide_artwork("lineare", kind)
    assert svg.status_code == 200 and product in svg.body.decode()
