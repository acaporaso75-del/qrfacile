"""A warehouse QR is an internal address, not a credential."""
from __future__ import annotations

import asyncio
from copy import deepcopy
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from qrfacile_app import auth_core
from qrfacile_app.modules import private_editor, publication
from qrfacile_app.modules.warehouse import internal_qr
from tests.test_menu_drafts import _request
from tests.test_warehouse_drafts import _row, warehouse_area  # noqa: F401 - existing isolated author fixture


@pytest.fixture
def internal_area(warehouse_area, monkeypatch):
    monkeypatch.setattr(internal_qr, "pg", private_editor.pg)
    monkeypatch.setattr(publication, "pg", private_editor.pg)
    monkeypatch.setattr(publication, "require_csrf", warehouse_area.csrf)
    return warehouse_area


def test_prepare_opens_only_the_existing_internal_address_and_changes_status_once(internal_area):
    row = _row()
    before = deepcopy(row)
    internal_area.cursor.fetchone.return_value = row
    internal_area.cursor.rowcount = 1

    def persist(sql, _params):
        if sql.startswith("UPDATE qr_items SET status='attiva'"):
            row["status"] = "attiva"

    internal_area.cursor.execute.side_effect = persist
    request = _request({private_editor.CSRF_FIELD: "fixture"})
    first = asyncio.run(internal_qr.prepare_internal_qr(request, 42))
    repeat = asyncio.run(internal_qr.prepare_internal_qr(request, 42))
    assert first.status_code == repeat.status_code == 303
    assert first.headers["location"] == repeat.headers["location"] == "/app/warehouse/qr/ITEMDEMO"
    assert row == {**before, "status": "attiva"}
    lock, update, second_lock = internal_area.cursor.execute.call_args_list
    assert lock == second_lock and "FOR UPDATE" in lock.args[0]
    assert lock.args[1] == (42, 11, "warehouse", "warehouse")
    assert "status='bozza'" in update.args[0] and update.args[1][-4:] == (42, 11, "warehouse", "warehouse")
    internal_area.connection.commit.assert_called_once()


def test_preparing_qr_requires_csrf_before_database(internal_area):
    internal_area.csrf.side_effect = HTTPException(403, "Richiesta non valida")
    with pytest.raises(HTTPException) as denied:
        asyncio.run(internal_qr.prepare_internal_qr(_request(), 42))
    assert denied.value.status_code == 403
    internal_area.cursor.execute.assert_not_called()


def test_scanning_without_session_uses_login_and_does_not_read_inventory(internal_area, monkeypatch):
    monkeypatch.setattr(private_editor, "require_any_role", auth_core.require_any_role)
    request = SimpleNamespace(
        cookies={}, state=SimpleNamespace(), url=SimpleNamespace(path="/app/warehouse/qr/ITEMDEMO", query=""),
    )
    with pytest.raises(HTTPException) as login:
        internal_qr.open_internal_qr(request, "ITEMDEMO")
    assert login.value.status_code == 303
    assert login.value.headers["Location"] == "/login?next=/app/warehouse/qr/ITEMDEMO"
    assert login.value.headers["Cache-Control"] == "no-store"
    internal_area.cursor.execute.assert_not_called()


def test_owner_reads_active_item_without_cookies_or_writes(internal_area):
    internal_area.cursor.fetchone.return_value = {**_row(), "status": "attiva"}
    response = internal_qr.open_internal_qr(_request(), "ITEMDEMO")
    html = response.body.decode()
    assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
    assert response.headers["x-robots-tag"] == "noindex" and response.headers["referrer-policy"] == "no-referrer"
    assert "0007-ab" in html and "Zona A / Scaffale 3" in html and "Scheda interna" in html
    assert 'href="/app/warehouse">Torna alle schede' in html and "set-cookie" not in response.headers
    sql, params = internal_area.cursor.execute.call_args.args
    assert sql.strip().startswith("SELECT")
    assert "slug=%s AND owner_user_id=%s AND module=%s AND qr_type=%s AND status='attiva'" in sql
    assert params == ("ITEMDEMO", 11, "warehouse", "warehouse")
    internal_area.connection.commit.assert_not_called()


@pytest.mark.parametrize("row", [None, _row(), {**_row(), "status": "sospesa"},
                                 {**_row(), "status": "attiva", "payload": {}}])
def test_draft_suspended_missing_or_invalid_item_cannot_be_read(internal_area, row):
    internal_area.cursor.fetchone.return_value = row
    with pytest.raises(HTTPException) as missing:
        internal_qr.open_internal_qr(_request(), "ITEMDEMO")
    assert missing.value.status_code == 404 and missing.value.headers["Cache-Control"] == "no-store"
    assert missing.value.detail == "Scheda non disponibile"


def test_other_account_cannot_use_qr_and_disabled_module_does_not_read_db(internal_area):
    internal_area.state["owner"] = 12
    internal_area.cursor.fetchone.return_value = None
    with pytest.raises(HTTPException) as missing:
        internal_qr.open_internal_qr(_request(), "ITEMDEMO")
    assert missing.value.status_code == 404
    assert internal_area.cursor.execute.call_args.args[1] == ("ITEMDEMO", 12, "warehouse", "warehouse")
    internal_area.cursor.reset_mock()
    internal_area.state["enabled"] = False
    with pytest.raises(HTTPException) as disabled:
        internal_qr.open_internal_qr(_request(), "ITEMDEMO")
    assert disabled.value.status_code == 404
    internal_area.cursor.execute.assert_not_called()
