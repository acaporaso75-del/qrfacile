"""Parole semplici del giro 10, senza database."""
import re
from types import SimpleNamespace

from qrfacile_app import landing_routes


def test_la_pagina_wine_non_parla_di_compliance():
    html = landing_routes.wine_home(SimpleNamespace(cookies={}, headers={}, state=SimpleNamespace())).body.decode()
    testo = re.sub(r"<[^>]*>", " ", re.sub(r"(?s)<(style|script)\b.*?</\1>", " ", html))
    assert "QRFACILE Wine" in testo
    assert "compliance" not in testo.lower()
