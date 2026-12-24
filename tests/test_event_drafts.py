"""A program draft is stored and previewed only inside its owner's module."""
from __future__ import annotations

import asyncio
import json

import psycopg
import pytest
from fastapi import HTTPException
from psycopg.rows import dict_row

from qrfacile_app.modules import private_editor
from qrfacile_app.modules.events import app_ui
from tests.test_event_program_content import _form
from tests.test_link_app_area import area as pg_area  # noqa: F401 - isolated PostgreSQL fixture
from tests.test_menu_drafts import _private_area, _request


@pytest.fixture
def events_area(monkeypatch):
    return _private_area(monkeypatch, module="events", slug="AGENDA42")


def _row():
    program = app_ui.PROGRAM.parse(_form(), {}, None, qr_item_id=0)
    return {"id": 42, "slug": "AGENDA42", "status": "bozza", "title": program["title"],
            "payload": {"type": app_ui.PROGRAM.key, "content": {app_ui.PROGRAM.key: program}}}


def test_program_editor_is_hidden_before_auth_and_storage_when_disabled(events_area):
    events_area.state["enabled"] = False
    with pytest.raises(HTTPException) as missing:
        app_ui.EDITOR.list_get(_request())
    assert missing.value.status_code == 404
    events_area.auth.assert_not_called()
    events_area.cursor.execute.assert_not_called()


def test_owner_creates_only_a_private_event_program(events_area):
    events_area.cursor.fetchone.return_value = {"id": 42}
    request = _request({**_form(), private_editor.CSRF_FIELD: "fixture"})
    response = asyncio.run(app_ui.EDITOR.new_post(request))
    assert response.status_code == 303 and response.headers["location"] == "/app/events/42?salvata=1"
    events_area.csrf.assert_called_once_with(request, "fixture")
    sql, params = events_area.cursor.execute.call_args.args
    assert "INSERT INTO qr_items" in sql and "'bozza'" in sql and "'none'" in sql
    assert params[:6] == (11, "events", "events", "AGENDA42", _row()["title"], "/a/AGENDA42")
    assert json.loads(params[6]) == _row()["payload"]
    events_area.connection.commit.assert_called_once()


def test_reopen_and_preview_uses_the_saved_order_without_writing(events_area):
    row = _row()
    events_area.cursor.fetchall.return_value = [row]
    events_area.cursor.fetchone.return_value = row
    assert 'href="/app/events/42"' in app_ui.EDITOR.list_get(_request()).body.decode()
    editor = app_ui.EDITOR.edit_get(_request(), 42)
    assert 'value="Benvenuto"' in editor.body.decode() and editor.headers["cache-control"] == "no-store"
    preview = app_ui.EDITOR.preview_get(_request(), 42)
    html = preview.body.decode()
    assert html.index("Benvenuto") < html.index("Laboratorio") and 'href="/app/events/42"' in html
    assert preview.headers["x-robots-tag"] == "noindex"
    assert events_area.cursor.execute.call_args.args[1] == (42, 11, "events", "events", False)
    assert all(call.args[0].strip().startswith("SELECT") for call in events_area.cursor.execute.call_args_list)
    events_area.connection.commit.assert_not_called()


def test_edit_stays_in_the_same_draft_and_preserves_slug(events_area):
    events_area.cursor.rowcount = 1
    request = _request({**_form(), "agenda_1_room": "Sala verde", private_editor.CSRF_FIELD: "fixture"})
    response = asyncio.run(app_ui.EDITOR.edit_post(request, 42))
    assert response.status_code == 303 and response.headers["location"] == "/app/events/42?salvata=1"
    sql, params = events_area.cursor.execute.call_args.args
    assert sql.strip().startswith("UPDATE qr_items") and "slug" not in sql
    assert params[-5:] == (42, 11, "events", "events", False)
    assert json.loads(params[1])["content"]["event_program"]["sessions"][1]["room"] == "Sala verde"
    events_area.connection.commit.assert_called_once()


def test_invalid_edit_keeps_pending_fields_and_does_not_replace_the_saved_agenda(events_area):
    events_area.cursor.fetchone.return_value = _row()
    request = _request({**_form(), "agenda_1_room": "Sala verde", "agenda_1_start": "2026-12-21T18:01"})
    response = asyncio.run(app_ui.EDITOR.edit_post(request, 42))
    assert response.status_code == 422 and "fuori dagli orari" in response.body.decode()
    assert 'value="Sala verde"' in response.body.decode() and 'value="2026-12-21T18:01"' in response.body.decode()
    events_area.cursor.execute.assert_called_once()
    assert events_area.cursor.execute.call_args.args[0].strip().startswith("SELECT")
    events_area.connection.commit.assert_not_called()


def test_other_owner_cannot_open_preview_or_edit_the_program(events_area):
    events_area.state["owner"] = 12
    events_area.cursor.fetchone.return_value = None
    events_area.cursor.rowcount = 0
    for read in (app_ui.EDITOR.edit_get, app_ui.EDITOR.preview_get):
        with pytest.raises(HTTPException) as missing:
            read(_request(), 42)
        assert missing.value.status_code == 404
        assert events_area.cursor.execute.call_args.args[1] == (42, 12, "events", "events", False)
    with pytest.raises(HTTPException) as missing:
        asyncio.run(app_ui.EDITOR.edit_post(_request(_form()), 42))
    assert missing.value.status_code == 404
    assert events_area.cursor.execute.call_args.args[1][-5:] == (42, 12, "events", "events", False)
    events_area.connection.commit.assert_not_called()


def test_csrf_is_required_before_any_write(events_area):
    events_area.csrf.side_effect = HTTPException(403, "Richiesta non valida")
    with pytest.raises(HTTPException) as denied:
        asyncio.run(app_ui.EDITOR.new_post(_request(_form())))
    assert denied.value.status_code == 403
    events_area.cursor.execute.assert_not_called()


@pytest.mark.integration
def test_program_draft_storage_uses_existing_qr_items(pg_area):
    store = app_ui.DRAFTS
    content = app_ui.PROGRAM.parse(_form(), {}, None, qr_item_id=0)
    with psycopg.connect(pg_area.url, row_factory=dict_row) as conn, conn.cursor() as cur:
        draft_id = store.create(cur, 1, content)
        saved = store.get(cur, 1, draft_id)
        assert saved and store.content(saved) == content
        assert store.get(cur, 2, draft_id) is None and not store.update(cur, 2, draft_id, content)
        edited = {**content, "title": "Agenda aggiornata"}
        assert store.update(cur, 1, draft_id, edited)
        updated = store.get(cur, 1, draft_id)
        assert updated and updated["status"] == "bozza" and updated["slug"] == saved["slug"]
        assert store.content(updated) == edited and store.get_published(cur, 1, draft_id) is None
        candidate = store.get_for_publication(cur, 1, draft_id)
        assert candidate and store.content(candidate) == edited
        assert not store.mark_published(cur, 2, draft_id)
        assert store.mark_published(cur, 1, draft_id)
        assert not store.mark_published(cur, 1, draft_id)
        published = store.get_published(cur, 1, draft_id)
        assert published and published["slug"] == saved["slug"] and store.content(published) == edited
        assert cur.execute("SELECT COUNT(*) AS n FROM credit_ledger").fetchone()["n"] == 0
