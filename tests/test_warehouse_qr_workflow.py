"""The acceptance bundle uses the real editor actions, not fixture HTML."""
from __future__ import annotations

import asyncio
import json
import re
import secrets
from contextlib import nullcontext
from functools import partial
from html import unescape
from http.cookies import SimpleCookie
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock
from urllib.parse import urlencode

import psycopg
import pytest
from fastapi import FastAPI, HTTPException
from psycopg.rows import dict_row

from qrfacile_app import auth_core, auth_routes, csrf_core, export_qr_ui
from qrfacile_app.modules import drafts, private_editor, publication, qr_files
from qrfacile_app.modules.warehouse import app_ui, internal_qr, qr_workflow
from qrfacile_app.modules.warehouse.export_ui import warehouse_qr_file
from qrfacile_app.modules.warehouse.internal_qr import open_internal_qr, prepare_internal_qr
from tests.test_link_app_area import area as pg_area  # noqa: F401 - isolated PostgreSQL fixture
from tests.test_menu_drafts import _request
from tests.test_warehouse_drafts import _row, warehouse_area  # noqa: F401 - existing isolated author fixture
from tests.test_warehouse_item_content import _form


def test_saved_draft_shows_only_a_csrf_protected_prepare_action(warehouse_area, monkeypatch):
    warehouse_area.cursor.fetchone.return_value = _row()
    monkeypatch.setattr(qr_workflow, "csrf_input", lambda _: '<input name="csrf_token" type="hidden" value="fixture">')
    html = qr_workflow.EDITOR.edit_get(_request(), 42).body.decode()
    start = html.index('<form method="post" action="/app/warehouse/42/prepare">')
    assert html.index("</form>") < start
    form = html[start:html.index("</form>", start)]
    assert "Prepara il QR interno" in form and 'name="csrf_token"' in form
    assert "userà la scheda salvata" in html
    assert "/qr.pdf" not in html and "/qr.png" not in html and "Apri QR interno" not in html
    assert 'href="/app/warehouse/42/preview"' in html


def test_ready_owner_sees_internal_address_and_the_three_existing_download_handlers(warehouse_area):
    warehouse_area.cursor.fetchone.return_value = {**_row(), "status": "attiva"}
    html = qr_workflow.EDITOR.edit_get(_request(), 42).body.decode()
    assert 'href="/app/warehouse/qr/ITEMDEMO">Apri QR interno' in html
    assert "Prepara il QR interno" not in html
    for fmt in ("pdf", "png", "svg"):
        assert html.count(f'href="/app/warehouse/42/qr.{fmt}"') == 1
    routes = {route.path: route.endpoint for route in qr_workflow.router.routes}
    assert routes["/app/warehouse/qr/{slug}"] is open_internal_qr
    assert routes["/app/warehouse/{draft_id}/prepare"] is prepare_internal_qr
    assert routes["/app/warehouse/{draft_id}/qr.{fmt}"] is warehouse_qr_file
    warehouse_area.connection.commit.assert_not_called()


def test_controls_absent_for_base_editor_unsaved_or_invalid_row(warehouse_area):
    warehouse_area.cursor.fetchone.return_value = {**_row(), "status": "attiva"}
    html = app_ui.EDITOR.edit_get(_request(), 42).body.decode()
    assert 'id="warehouse-qr-title"' not in html
    new = qr_workflow.EDITOR.new_get(_request()).body.decode()
    assert 'id="warehouse-qr-title"' not in new
    for changes in ({"slug": ""}, {"payload": {}}):
        warehouse_area.cursor.fetchone.return_value = {**_row(), **changes}
        assert 'id="warehouse-qr-title"' not in qr_workflow.EDITOR.edit_get(_request(), 42).body.decode()


def test_invalid_edit_or_other_account_cannot_offer_qr_actions(warehouse_area):
    warehouse_area.cursor.fetchone.return_value = _row()
    response = asyncio.run(qr_workflow.EDITOR.edit_post(_request({**_form(), "warehouse_code": ""}), 42))
    assert response.status_code == 422 and 'id="warehouse-qr-title"' not in response.body.decode()
    warehouse_area.connection.commit.assert_not_called()
    warehouse_area.state["owner"] = 12
    warehouse_area.cursor.fetchone.return_value = None
    with pytest.raises(HTTPException) as missing:
        qr_workflow.EDITOR.edit_get(_request(), 42)
    assert missing.value.status_code == 404


def _workflow_app(monkeypatch, pg):
    for module in (private_editor, publication, qr_files, internal_qr, auth_core, auth_routes):
        monkeypatch.setattr(module, "pg", pg)
    monkeypatch.setattr(private_editor.switches, "is_enabled", lambda module: module == "warehouse")
    monkeypatch.setattr(drafts, "new_slug", lambda: "ITEMDEMO")
    monkeypatch.setattr(csrf_core, "_secret", lambda: b"csrf-test-fixture")
    app = FastAPI()
    app.state.app_base_url = "https://warehouse.example.test"
    app.include_router(qr_workflow.router)
    return app


def _http(app, target, *, actor="owner-fixture", fields=None):
    path, _, query = target.partition("?")
    body = urlencode(fields).encode() if fields is not None else b""
    headers = [(b"host", b"browser.example.test")]
    if actor is not None:
        headers.append((b"cookie", f"{auth_core.COOKIE}={actor}".encode()))
    if fields is not None:
        headers.append((b"content-type", b"application/x-www-form-urlencoded"))
    scope = {
        "type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1",
        "scheme": "https", "method": "POST" if fields is not None else "GET",
        "path": path, "raw_path": path.encode(), "root_path": "", "query_string": query.encode(),
        "headers": headers, "server": ("browser.example.test", 443), "client": ("127.0.0.1", 1),
    }
    sent = []

    async def receive():
        return {"type": "http.request", "body": body, "more_body": False}

    async def send(message):
        sent.append(message)

    asyncio.run(app(scope, receive, send))
    return SimpleNamespace(status=sent[0]["status"], headers=dict(sent[0]["headers"]),
                           body=b"".join(message.get("body", b"") for message in sent[1:]))


def _form_csrf(page, action):
    assert page.status == 200
    html = page.body.decode()
    marker = f'action="{action}"'
    assert marker in html
    form = html.split(marker, 1)[1].split("</form>", 1)[0]
    match = re.search(r'name="csrf_token" value="([a-f0-9]{64})"', form)
    assert match is not None
    return {csrf_core.CSRF_FIELD: match.group(1)}


def _exercise_workflow(app, *, owner="owner-fixture", other="other-fixture"):
    request = partial(_http, app, actor=owner)
    root = "/app/warehouse"
    new = f"{root}/new"
    scan = f"{root}/qr/ITEMDEMO"
    empty = request(new)
    assert b'id="warehouse-qr-title"' not in empty.body
    saved = request(new, fields={**_form(), **_form_csrf(empty, new)})
    assert saved.status == 303
    editor = saved.headers[b"location"].decode().partition("?")[0]
    prepare, preview, png = (f"{editor}/{suffix}" for suffix in ("prepare", "preview", "qr.png"))
    draft = request(editor)
    assert f'href="{preview}"'.encode() in draft.body and png.encode() not in draft.body
    preview_page = request(preview)
    assert preview_page.status == 200 and b"Zona A / Scaffale 3" in preview_page.body
    assert request(scan).status == 404 and request(png).status == 404

    assert request(prepare, fields={}).status == 403
    other_token = _form_csrf(request(new, actor=other), new)
    assert request(editor, actor=other).status == 404
    assert request(prepare, actor=other, fields=other_token).status == 404
    for _ in range(2):
        result = request(prepare, fields=_form_csrf(draft, prepare))
        assert result.status == 303 and result.headers[b"location"] == scan.encode()

    ready = request(editor)
    assert f'href="{png}"'.encode() in ready.body and f'href="{scan}"'.encode() in ready.body
    original = request(png)
    assert original.status == 200 and original.headers[b"content-type"] == b"image/png"
    assert original.headers[b"cache-control"] == b"no-store"
    assert original.body.startswith(b"\x89PNG\r\n\x1a\n")
    assert original.body == export_qr_ui._qr_png(f"https://warehouse.example.test{scan}", 30, 600)
    card = request(scan)
    assert card.status == 200 and b"0007-ab" in card.body and b"Zona A / Scaffale 3" in card.body
    assert card.headers[b"cache-control"] == b"no-store" and b"set-cookie" not in card.headers
    for target in (scan, png):
        anonymous = request(target, actor=None)
        assert anonymous.status == 303 and anonymous.headers[b"location"] == f"/login?next={target}".encode()
        denied = request(target, actor=other)
        assert denied.status == 404 and b"0007-ab" not in denied.body

    update = request(editor, fields={**_form(), **_form_csrf(ready, editor),
                                     "warehouse_location": "Corsia C / Scaffale 7"})
    assert update.status == 303 and update.headers[b"location"] == saved.headers[b"location"]
    updated = request(scan)
    assert updated.status == 200 and b"Corsia C / Scaffale 7" in updated.body
    assert request(png).body == original.body
    return scan


def test_warehouse_routes_keep_an_existing_internal_qr_valid(monkeypatch):
    # Fake session lookup only for this in-memory run. Role checks and CSRF are real.
    monkeypatch.setattr(auth_core, "_session_user_id", {"owner-fixture": 1, "other-fixture": 2}.get)
    monkeypatch.setattr(auth_core, "_load_user", lambda user_id: {"id": user_id, "role": "business"})
    row = {}
    cursor = Mock()
    connection = SimpleNamespace(cursor=lambda **_: nullcontext(cursor), commit=Mock())
    writes = []

    def matches(values, key="id"):
        return tuple(values) == tuple(row[k] for k in (key, "owner", "module", "kind"))

    def execute(sql, params):
        sql = " ".join(sql.split())
        cursor.rowcount = 0
        cursor.fetchone.return_value = None
        if sql.startswith("INSERT INTO qr_items"):
            owner, module, kind, slug, title, path, payload, *_ = params
            assert not row and "'bozza'" in sql
            row.update(id=42, owner=owner, module=module, kind=kind, status="bozza", slug=slug,
                       title=title, path=path, payload=json.loads(payload))
            cursor.fetchone.return_value = {"id": row["id"]}
            writes.append("create")
            return
        assert "owner_user_id=%s AND module=%s AND qr_type=%s" in sql
        if sql.startswith("SELECT "):
            if matches(params[:4], "slug" if "WHERE slug=%s" in sql else "id"):
                if "AND status='attiva'" not in sql or row["status"] == "attiva" or "status='bozza' OR" in sql:
                    cursor.fetchone.return_value = row.copy()
        elif sql.startswith("UPDATE qr_items SET status='attiva'"):
            if matches(params[-4:]) and row["status"] == "bozza":
                row["status"] = "attiva"
                cursor.rowcount = 1
                writes.append("prepare")
        elif sql.startswith("UPDATE qr_items SET title=%s, payload=%s::jsonb"):
            if matches(params[3:7]) and (row["status"] == "bozza" or params[7]):
                row.update(title=params[0], payload=json.loads(params[1]))
                cursor.rowcount = 1
                writes.append("edit")
        else:
            raise AssertionError(f"Unexpected SQL in the warehouse workflow: {sql}")

    cursor.execute.side_effect = execute
    scan = _exercise_workflow(_workflow_app(monkeypatch, lambda: nullcontext(connection)))
    assert writes == ["create", "prepare", "edit"] and connection.commit.call_count == len(writes)
    assert row["owner"] == 1 and row["status"] == "attiva" and row["path"] == scan


def _login_from(app, login_url, email, password):
    page = _http(app, login_url, actor=None)
    assert page.status == 200 and b"Corsia C / Scaffale 7" not in page.body
    destination = re.search(r'name="next" value="([^"]*)"', page.body.decode())
    assert destination is not None
    result = _http(app, "/login", actor=None, fields={
        "email": email, "password": password, "next": unescape(destination.group(1)),
    })
    assert result.status == 303
    cookie = SimpleCookie(result.headers[b"set-cookie"].decode())[auth_core.COOKIE]
    assert cookie["httponly"] and cookie["secure"] and cookie["samesite"] == "lax"
    return cookie.value, result.headers[b"location"].decode()


@pytest.mark.integration
def test_warehouse_qr_opens_after_real_login_on_isolated_postgresql(pg_area, monkeypatch):
    password = secrets.token_urlsafe(24)
    login_migration = Path(__file__).resolve().parents[1] / "sql" / "2026_login_rate_limit.sql"
    with psycopg.connect(pg_area.url, autocommit=True) as conn:
        conn.execute("""
            ALTER TABLE users ADD COLUMN pass_hash text,
              ADD COLUMN email_verified integer NOT NULL DEFAULT 1,
              ADD COLUMN email_verification_required integer NOT NULL DEFAULT 1;
            CREATE TABLE sessions (
                token text PRIMARY KEY, user_id bigint NOT NULL REFERENCES users(id), created_at bigint NOT NULL
            );
        """)
        conn.execute(login_migration.read_text(encoding="utf-8"))
        conn.execute("UPDATE users SET pass_hash=%s WHERE id IN (1, 2)", (auth_routes.pbkdf2_sha256.hash(password),))

    app = _workflow_app(monkeypatch, lambda: psycopg.connect(pg_area.url, row_factory=dict_row))
    app.include_router(auth_routes.router)
    login = "/login?next=/app/warehouse"
    owner_email, other_email = "bar@example.test", "other@example.test"
    owner, _ = _login_from(app, login, owner_email, password)
    other, _ = _login_from(app, login, other_email, password)
    scan = _exercise_workflow(app, owner=owner, other=other)

    # A phone with no session opens the printed URL, then follows the real login redirect.
    unauthenticated = _http(app, scan, actor=None)
    assert unauthenticated.status == 303 and b"0007-ab" not in unauthenticated.body
    for email, expected in ((owner_email, 200), (other_email, 404)):
        session, destination = _login_from(app, unauthenticated.headers[b"location"].decode(), email, password)
        assert destination == scan
        scanned = _http(app, destination, actor=session)
        assert scanned.status == expected
        assert (b"Corsia C / Scaffale 7" in scanned.body) is (expected == 200)
        assert b"set-cookie" not in scanned.headers

    assert pg_area.sql("SELECT owner_user_id, status, public_path FROM qr_items") == [
        {"owner_user_id": 1, "status": "attiva", "public_path": scan},
    ]
    assert pg_area.sql("SELECT count(*) AS n FROM credit_ledger") == [{"n": 0}]
    assert pg_area.sql("SELECT count(*) AS n FROM qr_scan_daily") == [{"n": 0}]
