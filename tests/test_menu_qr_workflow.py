"""Exercise the local Menu routes as a browser would, without a network server."""
from __future__ import annotations

import asyncio
import re
from types import SimpleNamespace
from urllib.parse import urlencode

import psycopg
import pytest
from fastapi import FastAPI
from psycopg.rows import dict_row

from qrfacile_app import auth_core, csrf_core, export_qr_ui
from qrfacile_app.modules import drafts, public as public_modules, private_editor, publication, qr_files
from qrfacile_app.modules.menu import app_ui, qr_workflow
from tests.test_link_app_area import area as pg_area  # noqa: F401 - isolated PostgreSQL fixture
from tests.test_menu_drafts import FIELDS, _row, menu_area  # noqa: F401 - isolated editor fixture


def _request(app, target, *, actor="owner-fixture", fields=None):
    path, _, query = target.partition("?")
    headers = [(b"host", b"browser.example.test")]
    if actor is not None:
        headers.append((b"cookie", f"{auth_core.COOKIE}={actor}".encode()))
    if fields is not None:
        headers.append((b"content-type", b"application/x-www-form-urlencoded"))
    scope = {
        "type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "scheme": "https",
        "method": "POST" if fields is not None else "GET", "path": path, "raw_path": path.encode(),
        "root_path": "", "query_string": query.encode(), "headers": headers,
        "server": ("browser.example.test", 443), "client": ("127.0.0.1", 1),
    }
    messages = []

    async def receive():
        return {"type": "http.request", "body": urlencode(fields or {}).encode(), "more_body": False}

    async def send(message):
        messages.append(message)

    asyncio.run(app(scope, receive, send))
    return SimpleNamespace(status=messages[0]["status"], headers=dict(messages[0]["headers"]),
                           body=b"".join(message.get("body", b"") for message in messages[1:]))


def _csrf_from(page, action):
    assert page.status == 200
    marker = f'action="{action}"'
    html = page.body.decode()
    assert marker in html
    form = html.split(marker, 1)[1].split("</form>", 1)[0]
    match = re.search(r'name="csrf_token" value="([a-f0-9]{64})"', form)
    assert match is not None
    return {csrf_core.CSRF_FIELD: match.group(1)}


def test_base_editor_stays_unchanged_and_candidate_requires_a_valid_saved_row(menu_area, monkeypatch):
    menu_area.cursor.fetchone.return_value = _row()
    monkeypatch.setattr(csrf_core, "_secret", lambda: b"csrf-test-fixture")
    base = FastAPI()
    base.include_router(app_ui.router)
    candidate = FastAPI()
    candidate.include_router(qr_workflow.router)
    editor = "/app/menu/42"
    assert b'id="menu-qr-title"' not in _request(base, editor).body
    assert _request(base, f"{editor}/publish", fields={}).status == 404
    assert _request(base, "/r/MENUDEMO", actor=None).status == 404
    assert _request(base, f"{editor}/qr.png").status == 404

    draft = _request(candidate, editor)
    _csrf_from(draft, f"{editor}/publish")
    assert draft.body.index(b"</form>") < draft.body.index(b"Pubblica il men")
    assert b'id="menu-qr-title"' not in _request(candidate, "/app/menu/new").body
    for incomplete in ({"slug": ""}, {"payload": {}}):
        menu_area.cursor.fetchone.return_value = {**_row(), **incomplete}
        assert b'id="menu-qr-title"' not in _request(candidate, editor).body
    menu_area.connection.commit.assert_not_called()


@pytest.mark.integration
def test_restaurateur_publishes_and_prints_from_the_editor_on_isolated_postgresql(pg_area, monkeypatch):
    def pg():
        return psycopg.connect(pg_area.url, row_factory=dict_row)

    for module in (private_editor, qr_files, publication, public_modules):
        monkeypatch.setattr(module, "pg", pg)
    monkeypatch.setattr(drafts, "new_slug", lambda: "MENUDEMO")
    monkeypatch.setattr(csrf_core, "_secret", lambda: b"csrf-test-fixture")
    monkeypatch.setattr(auth_core, "_session_user_id", {"owner-fixture": 1, "other-fixture": 2}.get)
    monkeypatch.setattr(auth_core, "_load_user", lambda user_id: {"id": user_id, "role": "business"})
    enabled = {"menu"}
    monkeypatch.setattr(private_editor.switches, "is_enabled", enabled.__contains__)
    pg_area.sql("INSERT INTO qr_items (qr_type, slug, status, payload) VALUES ('external', %s, 'attiva', %s::jsonb)",
                ("LINKBETA", '{"url":"https://shop.example.test/listino"}'))
    app = FastAPI()
    app.state.app_base_url = "https://menu.example.test"
    app.include_router(qr_workflow.router)
    app.include_router(public_modules.router)

    new = "/app/menu/new"
    saved = _request(app, new, fields={**FIELDS, **_csrf_from(_request(app, new), new)})
    assert saved.status == 303
    editor = saved.headers[b"location"].decode().partition("?")[0]
    publish, preview, png = (f"{editor}/{suffix}" for suffix in ("publish", "preview", "qr.png"))
    scan = "/r/MENUDEMO"
    draft = _request(app, editor)
    assert f'href="{preview}"'.encode() in draft.body and png.encode() not in draft.body
    preview_page = _request(app, preview)
    assert preview_page.status == 200 and b"Tagliatelle" in preview_page.body
    assert _request(app, scan, actor=None).status == 404 and _request(app, png).status == 404
    assert _request(app, publish, fields={}).status == 403
    other_token = _csrf_from(_request(app, new, actor="other-fixture"), new)
    assert _request(app, publish, actor="other-fixture", fields=other_token).status == 404
    for _ in range(2):
        result = _request(app, publish, fields=_csrf_from(draft, publish))
        assert result.status == 303 and result.headers[b"location"] == editor.encode()

    ready = _request(app, editor)
    assert f'href="{scan}"'.encode() in ready.body and b"Scarica PDF per la stampa" in ready.body
    assert publish.encode() not in ready.body
    for ext, media in (("pdf", b"application/pdf"), ("svg", b"image/svg+xml"), ("png", b"image/png")):
        path = f"{editor}/qr.{ext}"
        assert f'href="{path}"'.encode() in ready.body
        file = _request(app, path)
        assert file.status == 200 and file.headers[b"content-type"] == media
        assert file.headers[b"content-disposition"].endswith(f'MENUDEMO.{ext}"'.encode())
        assert _request(app, path, actor="other-fixture").status == 404
    original = _request(app, png).body
    assert original.startswith(b"\x89PNG\r\n\x1a\n")
    assert original == export_qr_ui._qr_png(f"https://menu.example.test{scan}", 30, 600)
    guest = _request(app, scan, actor=None)
    assert guest.status == 200 and b"Tagliatelle" in guest.body and b"set-cookie" not in guest.headers

    token = _csrf_from(ready, editor)
    bad_save = _request(app, editor, fields={**FIELDS, **token, "menu_s1_d1_name": ""})
    assert bad_save.status == 422 and b"Tagliatelle" in _request(app, scan, actor=None).body
    saved_new = _request(app, editor, fields={**FIELDS, **token, "menu_s1_d1_name": "Risotto"})
    assert saved_new.status == 303 and saved_new.headers[b"location"] == saved.headers[b"location"]
    updated = _request(app, scan, actor=None)
    assert updated.status == 200 and b"Risotto" in updated.body and b"Tagliatelle" not in updated.body
    assert _request(app, png).body == original

    enabled.clear()
    assert _request(app, editor).status == 404 and _request(app, png).status == 404
    assert _request(app, scan, actor=None).status == 200
    beta = _request(app, "/d/LINKBETA", actor=None)
    assert beta.status == 302 and beta.headers[b"location"] == b"https://shop.example.test/listino"
    assert _request(app, "/d/MENUDEMO", actor=None).status == 404
    assert _request(app, "/r/LINKBETA", actor=None).status == 404
    assert pg_area.sql("SELECT owner_user_id, status, public_path, stats_level FROM qr_items WHERE module='menu'") == [
        {"owner_user_id": 1, "status": "attiva", "public_path": scan, "stats_level": "none"},
    ]
    for table in ("credit_ledger", "qr_scan_daily"):
        assert pg_area.sql(f"SELECT count(*) AS n FROM {table}") == [{"n": 0}]
