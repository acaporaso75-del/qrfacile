"""Warehouse item drafts keep their internal identity and owner isolation."""
from __future__ import annotations

import asyncio
import json

import psycopg
import pytest
from fastapi import HTTPException
from psycopg.rows import dict_row

from qrfacile_app.modules import private_editor, public as resolver
from qrfacile_app.modules.warehouse import app_ui
from tests.test_link_app_area import area as pg_area  # noqa: F401 - isolated PostgreSQL fixture
from tests.test_menu_drafts import _private_area, _request
from tests.test_module_public_resolver import REQUEST, _install
from tests.test_warehouse_item_content import _form


@pytest.fixture
def warehouse_area(monkeypatch):
    return _private_area(monkeypatch, module="warehouse", slug="ITEMDEMO")


def _row():
    item = app_ui.ITEM.parse(_form(), {}, None, qr_item_id=0)
    return {"id": 42, "slug": "ITEMDEMO", "title": item["title"], "status": "bozza",
            "payload": {"type": app_ui.ITEM.key, "content": {app_ui.ITEM.key: item}}}


def test_create_and_update_keep_the_item_private_and_the_address_unchanged(warehouse_area):
    warehouse_area.cursor.fetchone.return_value = {"id": 42}
    request = _request({**_form(), private_editor.CSRF_FIELD: "fixture"})
    created = asyncio.run(app_ui.EDITOR.new_post(request))
    assert created.status_code == 303 and created.headers["location"] == "/app/warehouse/42?salvata=1"
    warehouse_area.csrf.assert_called_once_with(request, "fixture")
    insert, params = warehouse_area.cursor.execute.call_args.args
    assert "INSERT INTO qr_items" in insert and "'bozza'" in insert and "'none'" in insert
    assert params[:6] == (11, "warehouse", "warehouse", "ITEMDEMO", _row()["title"], "/app/warehouse/qr/ITEMDEMO")
    assert json.loads(params[6]) == _row()["payload"]

    warehouse_area.cursor.rowcount = 1
    updated = asyncio.run(app_ui.EDITOR.edit_post(
        _request({**_form(), "warehouse_location": "Corsia B / Scaffale 5", private_editor.CSRF_FIELD: "fixture"}), 42,
    ))
    assert updated.status_code == 303 and updated.headers["location"] == created.headers["location"]
    sql, params = warehouse_area.cursor.execute.call_args.args
    assert sql.strip().startswith("UPDATE qr_items") and "slug" not in sql and "public_path" not in sql
    assert params[-5:] == (42, 11, "warehouse", "warehouse", True)
    item = json.loads(params[1])["content"]["warehouse_item"]
    assert item["code"] == "0007-ab" and item["location"] == "Corsia B / Scaffale 5"
    assert warehouse_area.connection.commit.call_count == 2


def test_owner_can_find_and_preview_saved_item_without_writes(warehouse_area):
    warehouse_area.cursor.fetchall.return_value = [_row()]
    warehouse_area.cursor.fetchone.return_value = _row()
    assert 'href="/app/warehouse/42"' in app_ui.EDITOR.list_get(_request()).body.decode()
    assert 'value="0007-ab"' in app_ui.EDITOR.edit_get(_request(), 42).body.decode()
    preview = app_ui.EDITOR.preview_get(_request(), 42)
    assert "Zona A / Scaffale 3" in preview.body.decode() and preview.headers["x-robots-tag"] == "noindex"
    assert all(call.args[0].strip().startswith("SELECT") for call in warehouse_area.cursor.execute.call_args_list)
    warehouse_area.connection.commit.assert_not_called()


def test_owner_can_reopen_active_item_with_an_internal_status_and_save_it(warehouse_area):
    row = {**_row(), "status": "attiva"}
    warehouse_area.cursor.fetchall.return_value = [row]
    warehouse_area.cursor.fetchone.return_value = row
    warehouse_area.cursor.rowcount = 1
    listing = app_ui.EDITOR.list_get(_request()).body.decode()
    assert 'href="/app/warehouse/42"' in listing and "QR interno pronto" in listing
    assert "· Pubblicato" not in listing
    assert warehouse_area.cursor.execute.call_args.args[1] == (11, "warehouse", "warehouse", True)
    editor = app_ui.EDITOR.edit_get(_request(), 42, salvata=True).body.decode()
    assert "Salva le modifiche" in editor and "Scheda aggiornata." in editor
    assert "Non serve ristamparlo" in editor and "Salva la bozza" not in editor
    assert 'href="/app/warehouse/42/preview"' not in editor

    fields = {**_form(), "warehouse_location": "Corsia B / Scaffale 5", private_editor.CSRF_FIELD: "fixture"}
    response = asyncio.run(app_ui.EDITOR.edit_post(_request(fields), 42))
    assert response.status_code == 303
    sql, params = warehouse_area.cursor.execute.call_args.args
    assert "status='bozza' OR (%s AND status='attiva')" in sql
    assert params[-5:] == (42, 11, "warehouse", "warehouse", True)
    assignment = sql.split("WHERE", 1)[0]
    assert all(column not in assignment for column in ("status", "slug", "public_path", "owner_user_id"))
    assert json.loads(params[1])["content"]["warehouse_item"]["location"] == "Corsia B / Scaffale 5"
    warehouse_area.connection.commit.assert_called_once()


def test_invalid_active_edit_does_not_replace_the_current_scan_content(warehouse_area):
    row = {**_row(), "status": "attiva"}
    warehouse_area.cursor.fetchone.return_value = row
    response = asyncio.run(app_ui.EDITOR.edit_post(
        _request({**_form(), "warehouse_code": "", "warehouse_location": "Corsia B"}), 42,
    ))
    assert response.status_code == 422 and "Salva le modifiche" in response.body.decode()
    assert 'value="Corsia B"' in response.body.decode()
    assert row == {**_row(), "status": "attiva"}
    warehouse_area.cursor.execute.assert_called_once()
    assert warehouse_area.cursor.execute.call_args.args[0].strip().startswith("SELECT")
    warehouse_area.connection.commit.assert_not_called()


def test_suspended_item_cannot_be_opened_or_updated(warehouse_area):
    warehouse_area.cursor.fetchone.return_value = {**_row(), "status": "sospesa"}
    warehouse_area.cursor.rowcount = 0
    with pytest.raises(HTTPException) as missing:
        app_ui.EDITOR.edit_get(_request(), 42)
    assert missing.value.status_code == 404
    with pytest.raises(HTTPException) as missing:
        asyncio.run(app_ui.EDITOR.edit_post(_request(_form()), 42))
    assert missing.value.status_code == 404
    warehouse_area.connection.commit.assert_not_called()


def test_invalid_edit_keeps_pending_fields_and_does_not_replace_item(warehouse_area):
    warehouse_area.cursor.fetchone.return_value = _row()
    fields = {**_form(), "warehouse_code": "", "warehouse_location": "Corsia B / Scaffale 5"}
    response = asyncio.run(app_ui.EDITOR.edit_post(_request(fields), 42))
    assert response.status_code == 422 and "Indica il codice interno." in response.body.decode()
    assert 'value="Corsia B / Scaffale 5"' in response.body.decode()
    warehouse_area.cursor.execute.assert_called_once()
    assert warehouse_area.cursor.execute.call_args.args[0].strip().startswith("SELECT")
    warehouse_area.connection.commit.assert_not_called()


def test_other_account_cannot_read_or_edit_item(warehouse_area):
    warehouse_area.state["owner"] = 12
    warehouse_area.cursor.fetchone.return_value = None
    warehouse_area.cursor.rowcount = 0
    for read in (app_ui.EDITOR.edit_get, app_ui.EDITOR.preview_get):
        with pytest.raises(HTTPException) as missing:
            read(_request(), 42)
        assert missing.value.status_code == 404
    with pytest.raises(HTTPException) as missing:
        asyncio.run(app_ui.EDITOR.edit_post(_request(_form()), 42))
    assert missing.value.status_code == 404
    assert warehouse_area.cursor.execute.call_args.args[1][-5:] == (42, 12, "warehouse", "warehouse", True)
    warehouse_area.connection.commit.assert_not_called()


def test_disabled_module_and_missing_csrf_refuse_access_before_storage(warehouse_area):
    warehouse_area.state["enabled"] = False
    with pytest.raises(HTTPException) as missing:
        app_ui.EDITOR.list_get(_request())
    assert missing.value.status_code == 404
    warehouse_area.auth.assert_not_called()
    warehouse_area.cursor.execute.assert_not_called()

    warehouse_area.state["enabled"] = True
    warehouse_area.csrf.side_effect = HTTPException(403, "Richiesta non valida")
    with pytest.raises(HTTPException) as denied:
        asyncio.run(app_ui.EDITOR.new_post(_request(_form())))
    assert denied.value.status_code == 403
    warehouse_area.cursor.execute.assert_not_called()


def test_legacy_link_reader_never_displays_warehouse_item(monkeypatch):
    # Even an active warehouse row is not a Link or a public content type.
    row = {**_row(), "status": "attiva", "module": "warehouse", "qr_type": "warehouse", "stats_level": "none"}
    store = _install(monkeypatch, {"ITEMDEMO": row})
    response = resolver.resolve_module_qr(REQUEST, "ITEMDEMO")
    assert response.status_code == 404 and "0007-ab" not in response.body.decode()
    assert store["commits"] == 0


@pytest.mark.integration
def test_item_draft_round_trip_in_existing_qr_items(pg_area):
    store = app_ui.DRAFTS
    content = app_ui.ITEM.parse(_form(), {}, None, qr_item_id=0)
    with psycopg.connect(pg_area.url, row_factory=dict_row) as conn, conn.cursor() as cur:
        draft_id = store.create(cur, 1, content)
        saved = store.get(cur, 1, draft_id)
        assert saved and store.content(saved) == content
        assert store.get(cur, 2, draft_id) is None and not store.update(cur, 2, draft_id, content)
        edited = {**content, "location": "Corsia B / Scaffale 5"}
        assert store.update(cur, 1, draft_id, edited)
        updated = store.get(cur, 1, draft_id)
        assert updated and updated["status"] == "bozza" and updated["slug"] == saved["slug"]
        assert store.content(updated) == edited and store.get_published(cur, 1, draft_id) is None
        assert store.get_published_by_slug(cur, 1, saved["slug"]) is None
        assert store.mark_published(cur, 1, draft_id)
        assert not store.mark_published(cur, 1, draft_id)
        active = store.get_published_by_slug(cur, 1, saved["slug"])
        assert active and store.content(active) == edited
        assert store.get_published_by_slug(cur, 2, saved["slug"]) is None
        assert store.update(cur, 1, draft_id, {**edited, "location": "Corsia C / Scaffale 1"})
        reopened = store.get_published_by_slug(cur, 1, saved["slug"])
        assert reopened and reopened["id"] == draft_id and reopened["status"] == "attiva"
        assert store.content(reopened)["location"] == "Corsia C / Scaffale 1"
        assert cur.execute("SELECT COUNT(*) AS n FROM credit_ledger").fetchone()["n"] == 0
