"""Published Menu data is readable only through its own module scope."""
from __future__ import annotations

from unittest.mock import Mock

import psycopg
import pytest
from psycopg.rows import dict_row

from qrfacile_app.modules import public as resolver
from qrfacile_app.modules.menu.public import resolve_menu_qr
from tests.test_link_app_area import area as pg_area  # noqa: F401 - isolated PostgreSQL fixture
from tests.test_module_public_resolver import REQUEST, _install


CONTENT = {"title": "Carta di prova", "sections": [
    {"title": "Primi", "dishes": [{"name": "Tagliatelle", "description": "Con basilico"}]},
]}
PAYLOAD = {"type": "restaurant_menu", "content": {"restaurant_menu": CONTENT}}


def _menu_row(**changes):
    return {"id": 42, "status": "attiva", "module": "menu", "qr_type": "menu",
            "payload": PAYLOAD, "stats_level": "detailed", **changes}


def test_published_menu_uses_its_own_renderer_and_does_not_record_visitors(monkeypatch):
    _install(monkeypatch, {"MENU42": _menu_row()})
    record = Mock()
    monkeypatch.setattr(resolver, "_record", record)
    response = resolve_menu_qr(REQUEST, "MENU42")
    assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
    assert "set-cookie" not in response.headers
    html = response.body.decode()
    assert "<h1>Carta di prova</h1>" in html and "<h3>Tagliatelle</h3>" in html
    assert "Anteprima privata" not in html and "<script" not in html and "/segnala/" not in html
    record.assert_not_called()


@pytest.mark.parametrize("changes", [
    {"status": "bozza"}, {"status": "sospesa"}, {"module": None, "qr_type": "external"},
    {"module": "link", "qr_type": "external"}, {"qr_type": "external"}, {"payload": {"url": "https://listino.example.test/"}},
])
def test_reader_rejects_non_menu_non_public_or_incomplete_rows(monkeypatch, changes):
    _install(monkeypatch, {"OUTSIDE": _menu_row(**changes)})
    response = resolve_menu_qr(REQUEST, "OUTSIDE")
    assert response.status_code == 404 and "Carta di prova" not in response.body.decode()


def test_link_beta_fallback_applies_only_to_link_and_only_without_a_different_module(monkeypatch):
    url = "https://listino.example.test/"
    legacy = {"id": 1, "status": "attiva", "module": None, "qr_type": "external",
              "payload": {"url": url}, "stats_level": "none"}
    _install(monkeypatch, {"BETA": legacy, "OTHER": {**legacy, "module": "menu"}})
    assert resolve_menu_qr(REQUEST, "BETA").status_code == 404
    redirect = resolver.resolve_module_qr(REQUEST, "BETA")
    assert redirect.status_code == 302 and redirect.headers["location"] == url
    assert resolver.resolve_module_qr(REQUEST, "OTHER").status_code == 404


@pytest.mark.integration
def test_menu_and_link_lookups_are_isolated_in_postgresql(pg_area, monkeypatch):
    import json

    with psycopg.connect(pg_area.url) as conn:
        conn.execute(
            """INSERT INTO qr_items (qr_type, module, status, slug, payload)
               VALUES ('menu', 'menu', 'attiva', 'MENU42', %s::jsonb),
                      ('external', NULL, 'attiva', 'BETA', %s::jsonb),
                      ('external', 'menu', 'attiva', 'OTHER', %s::jsonb)""",
            (json.dumps(PAYLOAD), *(json.dumps({"url": "https://listino.example.test/"}) for _ in range(2))),
        )
    monkeypatch.setattr(resolver, "pg", lambda: psycopg.connect(pg_area.url, row_factory=dict_row))
    assert resolve_menu_qr(REQUEST, "MENU42").status_code == 200
    assert resolve_menu_qr(REQUEST, "BETA").status_code == 404
    assert resolve_menu_qr(REQUEST, "OTHER").status_code == 404
    assert resolver.resolve_module_qr(REQUEST, "MENU42").status_code == 404
    assert resolver.resolve_module_qr(REQUEST, "BETA").status_code == 302
    assert resolver.resolve_module_qr(REQUEST, "OTHER").status_code == 404
