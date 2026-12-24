from datetime import datetime, timezone

import pytest

from qrfacile_app.marketing import THEMES, clean, ink, state
from qrfacile_app.marketing_ui import enabled, landing


def example(**kwargs):
    return clean({"brand": "Cantina di prova", "title": "Aperitivo", **kwargs})


@pytest.mark.parametrize("theme", THEMES)
def test_marketing_template(theme):
    d = example(
        theme=theme,
        body="<script>untrusted</script>",
        whatsapp="+39 000 000 0101",
        instagram="https://example.invalid/i",
        coupon="FESTA10",
    )
    html = landing(d).body.decode()
    assert "<script>untrusted" not in html and "&lt;script&gt;" in html
    assert "https://wa.me/390000000101" in html and "FESTA10" in html
    assert "https://example.invalid/i" in html and "mk-poster " + theme in html
    assert "/e/" not in html and "/c/" not in html and "analytics" not in html


@pytest.mark.parametrize(
    "bad",
    [
        {"title": ""},
        {"brand": " "},
        {"theme": "x"},
        {"color": "red"},
        {"url": "javascript:alert(1)"},
        {"url": "http://example.invalid"},
        {"whatsapp": "123"},
        {"linkedin": "https://localhost"},
        {"conditions": "senza codice"},
        {"cta": "senza url"},
        {"start": "2026-03-29T02:30"},
        {"end": "2026-10-25T02:30"},
        {"start": "2026-02-31T12:00"},
        {"start": "2026-06-01T10:00", "end": "2026-06-01T10:00"},
    ],
)
def test_bad_campaign(bad):
    with pytest.raises(ValueError):
        example(**bad)


def test_rome_window():
    d = example(start="2026-06-01T10:00", end="2026-06-01T11:00")
    now = datetime(2026, 6, 1, 8, tzinfo=timezone.utc)
    assert state(None, False, now) == "Bozza"
    assert state(d, False, now.replace(hour=7)) == "Programmata"
    assert state(d, False, now) == "Attiva"
    assert state(d, False, now.replace(hour=9)) == "Conclusa"
    assert state(d, True, now) == "Sospesa"


def test_default_off(monkeypatch):
    monkeypatch.delenv("QRFACILE_MARKETING", raising=False)
    assert not enabled()
    assert ink("#ffffff") == "#000" and ink("#000000") == "#fff"


def test_beta_window(monkeypatch):
    from datetime import timedelta
    from qrfacile_app.marketing_beta import active, window
    monkeypatch.setenv("QRFACILE_MARKETING", "1")
    monkeypatch.delenv("QRFACILE_MARKETING_START", raising=False)
    assert not active()
    monkeypatch.setenv("QRFACILE_MARKETING_START", "2026-12-24T11:00:00+01:00")
    start, end = window()
    assert active(start) and not active(start - timedelta(seconds=1))
    assert end - start == timedelta(days=90)
    assert active(end - timedelta(seconds=1)) and not active(end)
    monkeypatch.setenv("QRFACILE_MARKETING_START", "2026-12-24")
    assert not active()
