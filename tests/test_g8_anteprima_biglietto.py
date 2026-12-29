"""L'anteprima della bozza dichiara la sua icona: il browser non ne chiede una che la regola della pagina blocca."""
import re

from starlette.requests import Request

from qrfacile_app import business_card_ui as ui


def test_icona_dentro_la_pagina_e_regola_di_sicurezza_invariata(monkeypatch):
    monkeypatch.setattr(ui, "owner", lambda _request: 1)
    monkeypatch.setattr(ui, "card_row", lambda _slug, _uid: {"draft": {"first_name": "Ada", "last_name": "Prova"}})
    risposta = ui.preview(Request({"type": "http", "method": "GET", "path": "/", "headers": []}), "a" * 24)
    testa = risposta.body.decode().split("</head>")[0]
    assert len(re.findall(r'<link rel="icon" href="data:image/svg\+xml,[^"<>]+">', testa)) == 1
    assert risposta.headers["content-security-policy"] == (
        "default-src 'none'; img-src data:; style-src 'unsafe-inline'; frame-ancestors 'self'")
