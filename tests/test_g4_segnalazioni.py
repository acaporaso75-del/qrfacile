"""Segnalazioni: il codice del QR è un link solo se il QR esiste ancora."""
from __future__ import annotations

import re

import pytest

from tests.test_link_app_area import _create, _request, area  # noqa: F401 - fixture condivisa
from tests.test_link_legal_abuse import _abuse

pytestmark = pytest.mark.integration


@pytest.fixture
def reported(area, monkeypatch):  # noqa: F811
    ui = _abuse(area, monkeypatch)
    _create(area)
    slug = area.sql("SELECT slug FROM qr_items")[0]["slug"]
    ui.report_post(_request(), slug, reason="other", details="da guardare", website="")
    return lambda: ui.admin_reports(_request()).body.decode(), slug


def test_existing_qr_keeps_its_link(reported):
    html, slug = reported
    assert re.findall(r'<a href="(/d/[^"]*)"[^>]*>([^<]*)</a>', html()) == [(f"/d/{slug}", slug)]


def test_deleted_qr_shows_a_dash_without_link(area, reported):  # noqa: F811
    html, _ = reported
    area.sql("DELETE FROM qr_items")
    assert area.sql("SELECT qr_item_id FROM abuse_reports") == [{"qr_item_id": None}]
    page = html()
    assert "da guardare" in page and "Segna come gestita" in page
    assert '"/d/' not in page
    assert re.search(r'<p class="p">QR -\s', page)
