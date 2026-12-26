"""Menù drafts share qr_items but remain scoped to module, owner and state."""
from __future__ import annotations

import asyncio
import json
from contextlib import asynccontextmanager, nullcontext
from types import SimpleNamespace
from unittest.mock import Mock

import psycopg
import pytest
from fastapi import HTTPException
from psycopg.rows import dict_row

from qrfacile_app.modules import drafts, private_editor, publication as shared_publication
from qrfacile_app.modules.menu import app_ui, publication
from tests.test_link_app_area import area as pg_area  # noqa: F401 - isolated PostgreSQL fixture


FIELDS = {"menu_title": "Carta di prova", "menu_s1_title": "Primi", "menu_s1_d1_name": "Tagliatelle"}
CONTENT = {"title": "Carta di prova", "sections": [
    {"title": "Primi", "dishes": [{"name": "Tagliatelle", "description": ""}]},
]}


def _private_area(monkeypatch, *, module: str, slug: str):
    state = {"enabled": True, "owner": 11}
    cursor = Mock()
    connection = SimpleNamespace(cursor=lambda **_: nullcontext(cursor), commit=Mock())
    csrf = Mock()
    auth = Mock(side_effect=lambda *_: {"id": state["owner"], "role": "business", "email": ""})
    monkeypatch.setattr(private_editor.switches, "is_enabled", lambda key: key == module and state["enabled"])
    monkeypatch.setattr(private_editor, "pg", lambda: nullcontext(connection))
    monkeypatch.setattr(private_editor, "require_any_role", auth)
    monkeypatch.setattr(private_editor, "require_csrf", csrf)
    monkeypatch.setattr(private_editor, "csrf_input", lambda _: "")
    monkeypatch.setattr(drafts, "new_slug", lambda: slug)
    return SimpleNamespace(state=state, cursor=cursor, connection=connection, csrf=csrf, auth=auth)


@pytest.fixture
def menu_area(monkeypatch):
    return _private_area(monkeypatch, module="menu", slug="MENUDEMO")


def _request(form=None):
    @asynccontextmanager
    async def get_form(**_):
        yield form or {}

    return SimpleNamespace(form=get_form)


def _row(status="bozza"):
    return {"id": 42, "title": CONTENT["title"], "slug": "MENUDEMO",
            "status": status, "payload": {"type": "restaurant_menu", "content": {"restaurant_menu": CONTENT}}}


def test_menu_is_hidden_while_disabled_even_before_authentication(menu_area):
    menu_area.state["enabled"] = False
    for read in (app_ui.list_menus, app_ui.new_menu_get, lambda r: app_ui.preview_menu(r, 42)):
        with pytest.raises(HTTPException) as missing:
            read(_request())
        assert missing.value.status_code == 404
    with pytest.raises(HTTPException) as missing:
        asyncio.run(app_ui.new_menu_post(_request(FIELDS)))
    assert missing.value.status_code == 404
    menu_area.auth.assert_not_called()
    menu_area.cursor.execute.assert_not_called()


def test_save_creates_only_a_private_menu_draft(menu_area):
    menu_area.cursor.fetchone.return_value = {"id": 42}
    request = _request({**FIELDS, private_editor.CSRF_FIELD: "fixture"})
    response = asyncio.run(app_ui.new_menu_post(request))

    menu_area.csrf.assert_called_once_with(request, "fixture")
    assert response.status_code == 303 and response.headers["location"] == "/app/menu/42?salvata=1"
    menu_area.cursor.execute.assert_called_once()
    sql, params = menu_area.cursor.execute.call_args.args
    assert "INSERT INTO qr_items" in sql and "'bozza'" in sql and "'none'" in sql
    assert params[:6] == (11, "menu", "menu", "MENUDEMO", CONTENT["title"], "/r/MENUDEMO")
    assert json.loads(params[6]) == _row()["payload"]
    menu_area.connection.commit.assert_called_once()


def test_other_owner_cannot_read_or_update_a_draft(menu_area):
    menu_area.state["owner"] = 12
    menu_area.cursor.fetchone.return_value = None
    menu_area.cursor.rowcount = 0
    for read in (app_ui.edit_menu_get, app_ui.preview_menu):
        with pytest.raises(HTTPException) as missing:
            read(_request(), 42)
        assert missing.value.status_code == 404
        sql, params = menu_area.cursor.execute.call_args.args
        assert "owner_user_id=%s" in sql and "qr_type=%s" in sql and "module=%s" in sql
        assert "status='bozza'" in sql and "status='attiva'" in sql
        assert params == (42, 12, "menu", "menu", True)
    with pytest.raises(HTTPException) as missing:
        asyncio.run(app_ui.edit_menu_post(_request(FIELDS), 42))
    assert missing.value.status_code == 404
    sql, params = menu_area.cursor.execute.call_args.args
    assert "WHERE id=%s AND owner_user_id=%s AND module=%s AND qr_type=%s" in sql
    assert "status='bozza'" in sql and "status='attiva'" in sql
    assert params[-5:] == (42, 12, "menu", "menu", True)
    assert "slug=" not in sql
    menu_area.connection.commit.assert_not_called()


def test_owner_lists_reopens_and_previews_own_saved_fields(menu_area):
    menu_area.cursor.fetchall.return_value = [_row()]
    listing = app_ui.list_menus(_request()).body.decode()
    assert 'href="/app/menu/42"' in listing and "Carta di prova" in listing
    assert menu_area.cursor.execute.call_args.args[1] == (11, "menu", "menu", True)
    menu_area.cursor.fetchone.return_value = _row()
    page = app_ui.edit_menu_get(_request(), 42)
    assert page.headers["cache-control"] == "no-store"
    assert 'value="Tagliatelle"' in page.body.decode() and 'href="/app/menu/42/preview"' in page.body.decode()
    preview = app_ui.preview_menu(_request(), 42)
    assert "<h3>Tagliatelle</h3>" in preview.body.decode()
    assert preview.headers["x-robots-tag"] == "noindex"
    menu_area.connection.commit.assert_not_called()


def test_invalid_form_preserves_fields_without_a_write(menu_area):
    response = asyncio.run(app_ui.new_menu_post(_request({**FIELDS, "menu_s1_title": ""})))
    assert response.status_code == 422
    assert "Dai un nome alla sezione 1." in response.body.decode()
    assert 'value="Tagliatelle"' in response.body.decode()
    menu_area.cursor.execute.assert_not_called()


def test_invalid_csrf_prevents_a_write(menu_area):
    menu_area.csrf.side_effect = HTTPException(403, "Richiesta non valida")
    with pytest.raises(HTTPException) as rejected:
        asyncio.run(app_ui.new_menu_post(_request(FIELDS)))
    assert rejected.value.status_code == 403
    menu_area.cursor.execute.assert_not_called()


def test_owner_can_find_and_reopen_the_published_menu(menu_area):
    row = _row("attiva")
    menu_area.cursor.fetchall.return_value = [row, {**_row(), "id": 43, "title": "Bozza di prova"}]
    listing = app_ui.list_menus(_request()).body.decode()
    assert 'href="/app/menu/42"' in listing and "Pubblicato" in listing and "Bozza di prova" in listing
    menu_area.cursor.fetchone.return_value = row
    edit = app_ui.edit_menu_get(_request(), 42, salvata=True).body.decode()
    assert "Salva le modifiche" in edit and "Menù aggiornato." in edit and "Non serve ristamparlo" in edit
    assert 'href="/app/menu/42/preview"' not in edit
    with pytest.raises(HTTPException) as unavailable:
        app_ui.preview_menu(_request(), 42)
    assert unavailable.value.status_code == 404


def test_save_editable_menu_changes_content_but_not_status_slug_or_path(menu_area):
    menu_area.cursor.rowcount = 1
    response = asyncio.run(app_ui.edit_menu_post(_request({**FIELDS, "menu_s1_d1_name": "Ravioli"}), 42))
    assert response.status_code == 303 and response.headers["location"] == "/app/menu/42?salvata=1"
    menu_area.cursor.execute.assert_called_once()
    sql, params = menu_area.cursor.execute.call_args.args
    fields, scope = sql.split("WHERE", 1)
    assert "SET title=%s, payload=%s::jsonb, updated_at=%s" in fields
    assert all(field not in fields for field in ("status", "slug", "public_path", "owner_user_id"))
    assert "status='bozza'" in scope and "status='attiva'" in scope
    assert params[-5:] == (42, 11, "menu", "menu", True)
    assert json.loads(params[1])["content"]["restaurant_menu"]["sections"][0]["dishes"][0]["name"] == "Ravioli"
    menu_area.connection.commit.assert_called_once()


def test_an_invalid_published_edit_never_overwrites_current_content(menu_area):
    row = _row("attiva")
    menu_area.cursor.fetchone.return_value = row
    response = asyncio.run(app_ui.edit_menu_post(_request({**FIELDS, "menu_s1_title": ""}), 42))
    assert response.status_code == 422 and "Salva le modifiche" in response.body.decode()
    assert "Dai un nome alla sezione 1." in response.body.decode()
    menu_area.cursor.execute.assert_called_once()
    assert menu_area.cursor.execute.call_args.args[0].strip().startswith("SELECT")
    assert row == _row("attiva")
    menu_area.connection.commit.assert_not_called()


def test_published_updates_are_opt_in_for_future_modules(menu_area):
    store = drafts.ModuleDrafts("quiz", "q", "test_quiz")
    menu_area.cursor.rowcount = 0
    assert not store.update(menu_area.cursor, 11, 42, CONTENT)
    assert menu_area.cursor.execute.call_args.args[1][-1] is False


@pytest.fixture
def publish_area(menu_area, monkeypatch):
    monkeypatch.setattr(shared_publication, "pg", private_editor.pg)
    monkeypatch.setattr(shared_publication, "require_csrf", menu_area.csrf)
    return menu_area


def test_publish_uses_owner_lock_and_is_idempotent_on_same_slug(publish_area):
    row = {**_row(), "status": "bozza"}
    publish_area.cursor.fetchone.return_value = row
    publish_area.cursor.rowcount = 1

    def persist(sql, _params):
        if sql.startswith("UPDATE qr_items SET status='attiva'"):
            row["status"] = "attiva"

    publish_area.cursor.execute.side_effect = persist
    request = _request({private_editor.CSRF_FIELD: "fixture"})
    first = asyncio.run(publication.publish_menu(request, 42))
    retry = asyncio.run(publication.publish_menu(request, 42))
    assert first.status_code == retry.status_code == 303
    assert first.headers["location"] == retry.headers["location"] == "/r/MENUDEMO"
    assert row == {**_row(), "status": "attiva"}
    select, update, reselect = publish_area.cursor.execute.call_args_list
    sql, params = select.args
    assert "FOR UPDATE" in sql and params == (42, 11, "menu", "menu")
    assert "owner_user_id=%s AND module=%s AND qr_type=%s" in sql
    sql, params = update.args
    assert "status='attiva'" in sql and "status='bozza'" in sql
    assert "slug" not in sql and "payload" not in sql and params[-4:] == (42, 11, "menu", "menu")
    assert select == reselect
    publish_area.connection.commit.assert_called_once()


@pytest.mark.parametrize(("row", "status"), [
    (None, 404),
    ({**_row(), "status": "sospesa"}, 404),
    ({**_row(), "status": "bozza", "payload": {}}, 422),
    ({**_row(), "status": "bozza", "slug": ""}, 422),
])
def test_publication_refuses_unknown_suspended_or_incomplete_rows(publish_area, row, status):
    publish_area.cursor.fetchone.return_value = row
    with pytest.raises(HTTPException) as rejected:
        asyncio.run(publication.publish_menu(_request({private_editor.CSRF_FIELD: "fixture"}), 42))
    assert rejected.value.status_code == status
    publish_area.cursor.execute.assert_called_once()
    assert publish_area.cursor.execute.call_args.args[0].strip().startswith("SELECT")
    publish_area.connection.commit.assert_not_called()


def test_publication_requires_csrf_before_taking_the_lock(publish_area):
    publish_area.csrf.side_effect = HTTPException(403, "Richiesta non valida")
    with pytest.raises(HTTPException) as rejected:
        asyncio.run(publication.publish_menu(_request(), 42))
    assert rejected.value.status_code == 403
    publish_area.cursor.execute.assert_not_called()


@pytest.mark.integration
def test_menu_draft_round_trip_in_shared_qr_items(pg_area):
    store = app_ui.DRAFTS
    with psycopg.connect(pg_area.url, row_factory=dict_row) as conn, conn.cursor() as cur:
        draft_id = store.create(cur, 1, CONTENT)
        saved = store.get(cur, 1, draft_id)
        assert saved and store.content(saved) == CONTENT
        assert store.get(cur, 2, draft_id) is None and not store.update(cur, 2, draft_id, CONTENT)
        updated = {**CONTENT, "title": "Carta aggiornata"}
        assert store.update(cur, 1, draft_id, updated)
        assert store.get(cur, 1, draft_id)["slug"] == saved["slug"]
        row = cur.execute(
            "SELECT qr_type, module, status, public_path, stats_level FROM qr_items WHERE id=%s", (draft_id,),
        ).fetchone()
        assert row == {"qr_type": "menu", "module": "menu", "status": "bozza",
                       "public_path": f"/r/{saved['slug']}", "stats_level": "none"}
        candidate = store.get_for_publication(cur, 1, draft_id)
        assert candidate and candidate["status"] == "bozza" and candidate["slug"] == saved["slug"]
        assert not store.mark_published(cur, 2, draft_id)
        assert store.mark_published(cur, 1, draft_id)
        assert not store.mark_published(cur, 1, draft_id)
        assert store.get_for_publication(cur, 1, draft_id)["status"] == "attiva"
        assert store.update(cur, 1, draft_id, {**CONTENT, "title": "Carta pubblicata aggiornata"})
        final = store.get_published(cur, 1, draft_id)
        assert final and final["slug"] == saved["slug"] and final["status"] == "attiva"
        assert store.content(final)["title"] == "Carta pubblicata aggiornata"
        assert cur.execute("SELECT COUNT(*) AS n FROM credit_ledger").fetchone()["n"] == 0
