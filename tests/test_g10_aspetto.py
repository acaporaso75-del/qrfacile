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
