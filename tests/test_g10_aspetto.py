"""Parole semplici del giro 10, senza database."""
import re
from types import SimpleNamespace

from qrfacile_app import landing_routes
from qrfacile_app.modules import billing_ui
from qrfacile_app.pricing_config import EU_VAT_RATES


def test_la_pagina_wine_non_parla_di_compliance():
    html = landing_routes.wine_home(SimpleNamespace(cookies={}, headers={}, state=SimpleNamespace())).body.decode()
    testo = re.sub(r"<[^>]*>", " ", re.sub(r"(?s)<(style|script)\b.*?</\1>", " ", html))
    assert "QRFACILE Wine" in testo
    assert "compliance" not in testo.lower()


def test_ogni_paese_ha_il_nome_italiano():
    assert set(billing_ui.COUNTRY_NAMES) == set(EU_VAT_RATES)
    assert billing_ui.COUNTRY_NAMES["IT"] == "Italia"


def test_ogni_valore_della_scelta_del_paese_resta_testo(monkeypatch):
    class Finta:
        def __enter__(self):
            return self

        def __exit__(self, *_):
            return False

        def cursor(self, **_):
            return self

    insolito = 'a"b<i>'
    monkeypatch.setattr(billing_ui, "require_any_role", lambda *_: {"id": 1, "role": "winery", "email": "c@example.test"})
    monkeypatch.setattr(billing_ui, "pg", Finta)
    monkeypatch.setattr(billing_ui, "load_billing_profile", lambda *_: {"country": insolito})
    monkeypatch.setattr(billing_ui, "registration_form", lambda *_, **__: SimpleNamespace(values={}))
    monkeypatch.setattr(billing_ui, "csrf_input", lambda *_: "")
    monkeypatch.setattr(billing_ui, "registration_response", lambda html, *_: html)
    monkeypatch.setattr(billing_ui, "page", lambda **parti: parti["body_html"])
    html = billing_ui.billing_profile_get(SimpleNamespace(), next="")
    assert insolito not in html
    assert f'<option value="{billing_ui.esc(insolito)}" selected>' in html
    assert '<option value="DE">Germania</option>' in html
