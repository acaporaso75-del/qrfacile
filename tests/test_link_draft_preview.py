"""The owner can check a saved destination before publishing a Link QR."""
from __future__ import annotations

from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from fastapi import HTTPException

from qrfacile_app.modules.link import app_ui


@pytest.fixture
def render_detail(monkeypatch):
    user = {"id": 1, "email": "owner@example.test", "role": "business"}
    request = SimpleNamespace(
        app=SimpleNamespace(state=SimpleNamespace(app_base_url="https://app.example.test")),
        url=SimpleNamespace(scheme="https"),
        headers={},
    )
    monkeypatch.setattr(app_ui, "require_any_role", lambda *a, **k: user)
    monkeypatch.setattr(app_ui.switches, "migration_applied", lambda: True)
    monkeypatch.setattr(app_ui.switches, "is_enabled", lambda key: key == "link")
    monkeypatch.setattr(app_ui, "csrf_input", lambda request: "")

    def render(payload, *, status="bozza", owner=1):
        row = {
            "id": 42, "slug": "LINK42", "title": "Listino", "owner_user_id": owner,
            "status": status, "payload": payload, "stats_level": "none",
        }
        cursor = SimpleNamespace(execute=Mock(), fetchone=lambda: row)
        conn = SimpleNamespace(cursor=lambda **_: nullcontext(cursor))
        monkeypatch.setattr(app_ui, "pg", lambda: nullcontext(conn))
        response = app_ui.link_detail(request, row["id"])
        cursor.execute.assert_called_once()
        assert cursor.execute.call_args.args[0].strip().startswith("SELECT")
        return response.body.decode()

    return render


def test_draft_links_directly_to_its_saved_destination(render_detail):
    html = render_detail({"type": "link", "content": {
        "link": {"url": "https://listino.example.test/?a=1&b=2"},
    }})
    assert (
        'href="https://listino.example.test/?a=1&amp;b=2" target="_blank" '
        'rel="noopener noreferrer">Apri il link salvato</a>'
    ) in html
    assert "chi lo scansiona non può ancora aprirlo" in html
    assert 'href="/d/LINK42"' not in html
    assert "https://app.example.test/d/LINK42" in html


@pytest.mark.parametrize("payload", [
    {"type": "link", "content": {}},
    {"type": "link", "content": {"link": {"url": "non è un indirizzo"}}},
    {"type": "pdf", "content": {"link": {"url": "https://old.example.test/"}}},
])
def test_empty_invalid_or_inactive_destination_has_no_draft_preview(render_detail, payload):
    html = render_detail(payload)
    assert "Apri il link salvato" not in html
    assert 'href="/d/LINK42"' not in html


def test_published_qr_keeps_its_public_test_link(render_detail):
    html = render_detail({"url": "https://listino.example.test/"}, status="attiva")
    assert 'href="/d/LINK42"' in html
    assert "Prova il QR" in html
    assert "Apri il link salvato" not in html


def test_other_account_cannot_see_the_draft_preview(render_detail):
    with pytest.raises(HTTPException) as exc:
        render_detail({"url": "https://listino.example.test/"}, owner=2)
    assert exc.value.status_code == 403
