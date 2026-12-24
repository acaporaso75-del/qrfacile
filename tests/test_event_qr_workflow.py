"""A printed Event QR keeps opening the program after a room change."""
import psycopg
import pytest
from fastapi import FastAPI
from psycopg.rows import dict_row

from qrfacile_app import auth_core, csrf_core, export_qr_ui
from qrfacile_app.modules import drafts, private_editor, public, publication, qr_files
from qrfacile_app.modules.events import app_ui, qr_workflow
from tests.module_http import form_csrf, request
from tests.test_event_drafts import _row, events_area  # noqa: F401 - isolated editor fixture
from tests.test_event_program_content import _form
from tests.test_link_app_area import area as pg_area  # noqa: F401 - isolated PostgreSQL fixture


def test_program_qr_actions_and_live_editing_are_only_in_the_local_router(events_area, monkeypatch):
    base = FastAPI()
    base.include_router(app_ui.router)
    pilot = FastAPI()
    pilot.include_router(qr_workflow.router)
    monkeypatch.setattr(csrf_core, "_secret", lambda: b"csrf-test-fixture")
    editor = "/app/events/42"
    events_area.cursor.fetchone.return_value = _row()
    assert b'id="module-qr-title"' not in request(base, editor).body
    assert request(base, f"{editor}/publish", fields={}).status == 404
    assert request(base, f"{editor}/qr.png").status == 404
    assert request(base, "/a/AGENDA42", actor=None).status == 404
    form_csrf(request(pilot, editor), f"{editor}/publish")

    events_area.cursor.fetchone.return_value = {**_row(), "status": "attiva"}
    ready = request(pilot, editor)
    assert ready.status == 200 and b"Salva le modifiche" in ready.body
    assert b'href="/a/AGENDA42"' in ready.body and b'href="/app/events/42/qr.pdf"' in ready.body
    assert request(base, editor).status == 404
    events_area.connection.commit.assert_not_called()


@pytest.mark.integration
def test_organizer_changes_a_room_without_reprinting_the_program_qr(pg_area, monkeypatch):
    def pg():
        return psycopg.connect(pg_area.url, row_factory=dict_row)

    for module in (private_editor, public, publication, qr_files):
        monkeypatch.setattr(module, "pg", pg)
    monkeypatch.setattr(drafts, "new_slug", lambda: "AGENDA42")
    monkeypatch.setattr(csrf_core, "_secret", lambda: b"csrf-test-fixture")
    monkeypatch.setattr(auth_core, "_session_user_id", {"owner-fixture": 1, "other-fixture": 2}.get)
    monkeypatch.setattr(auth_core, "_load_user", lambda user_id: {"id": user_id, "role": "business"})
    enabled = {"events"}
    monkeypatch.setattr(private_editor.switches, "is_enabled", enabled.__contains__)
    app = FastAPI()
    app.state.app_base_url = "https://event.example.test"
    app.include_router(qr_workflow.router)
    app.include_router(public.router)

    new = "/app/events/new"
    saved = request(app, new, fields={**_form(), **form_csrf(request(app, new), new)})
    assert saved.status == 303
    editor = saved.headers[b"location"].decode().partition("?")[0]
    publish, preview, pdf, png = (f"{editor}/{suffix}" for suffix in ("publish", "preview", "qr.pdf", "qr.png"))
    scan = "/a/AGENDA42"
    draft = request(app, editor)
    assert f'href="{preview}"'.encode() in draft.body and pdf.encode() not in draft.body
    preview_page = request(app, preview)
    assert preview_page.status == 200 and b"Sala blu" in preview_page.body
    assert request(app, scan, actor=None).status == 404 and request(app, pdf).status == 404
    assert request(app, publish, fields={}).status == 403
    other_token = form_csrf(request(app, new, actor="other-fixture"), new)
    assert request(app, publish, actor="other-fixture", fields=other_token).status == 404
    for _ in range(2):
        result = request(app, publish, fields=form_csrf(draft, publish))
        assert result.status == 303 and result.headers[b"location"] == editor.encode()

    ready = request(app, editor)
    assert ready.status == 200 and b"Salva le modifiche" in ready.body
    assert f'href="{pdf}"'.encode() in ready.body and f'href="{scan}"'.encode() in ready.body
    assert f'href="{editor}"'.encode() in request(app, "/app/events").body
    pdf_file = request(app, pdf)
    assert pdf_file.status == 200 and pdf_file.body.startswith(b"%PDF-")
    assert request(app, pdf, actor="other-fixture").status == 404
    original = request(app, png)
    assert original.status == 200 and original.body.startswith(b"\x89PNG\r\n\x1a\n")
    assert original.body == export_qr_ui._qr_png(f"https://event.example.test{scan}", 30, 600)
    identity = "SELECT id, owner_user_id, status, slug, public_path, stats_level FROM qr_items"
    current = pg_area.sql(identity)
    assert len(current) == 1 and current[0]["public_path"] == scan and current[0]["status"] == "attiva"
    previous_page = request(app, scan, actor=None)
    assert previous_page.status == 200 and b"Sala blu" in previous_page.body
    assert previous_page.body.index(b"Benvenuto") < previous_page.body.index(b"Laboratorio")

    changed = {**_form(), "agenda_1_room": "Sala verde"}
    assert request(app, editor, actor="other-fixture", fields={**changed, **other_token}).status == 404
    invalid = {**changed, "agenda_1_start": "2026-12-22T11:00", **form_csrf(ready, editor)}
    assert request(app, editor, fields=invalid).status == 422
    assert request(app, scan, actor=None).body == previous_page.body
    update = request(app, editor, fields={**changed, **form_csrf(ready, editor)})
    assert update.status == 303 and update.headers[b"location"] == saved.headers[b"location"]
    assert request(app, png).body == original.body and pg_area.sql(identity) == current

    enabled.clear()
    assert request(app, editor).status == 404 and request(app, pdf).status == 404
    guest = request(app, scan, actor=None)
    assert guest.status == 200 and b"Sala verde" in guest.body and b"Sala blu" not in guest.body
    assert b"set-cookie" not in guest.headers and request(app, "/d/AGENDA42", actor=None).status == 404
    assert pg_area.sql("SELECT count(*) AS n FROM credit_ledger") == [{"n": 0}]
    assert pg_area.sql("SELECT count(*) AS n FROM qr_scan_daily") == [{"n": 0}]
