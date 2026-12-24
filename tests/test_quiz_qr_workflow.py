"""Local acceptance: a published Quiz can be reopened and printed, not edited."""
import psycopg
import pytest
from fastapi import FastAPI
from psycopg.rows import dict_row

from qrfacile_app import auth_core, csrf_core, export_qr_ui
from qrfacile_app.modules import drafts, private_editor, public, publication, qr_files
from qrfacile_app.modules.quiz import app_ui, qr_workflow
from tests.module_http import form_csrf, request
from tests.test_link_app_area import area as pg_area  # noqa: F401 - isolated PostgreSQL fixture
from tests.test_quiz_drafts import _row, quiz_area  # noqa: F401 - isolated editor fixture
from tests.test_training_quiz_content import _form


def test_published_actions_are_read_only_and_absent_from_the_base_router(quiz_area, monkeypatch):
    base = FastAPI()
    base.include_router(app_ui.router)
    pilot = FastAPI()
    pilot.include_router(qr_workflow.router)
    monkeypatch.setattr(csrf_core, "_secret", lambda: b"csrf-test-fixture")
    quiz_area.cursor.fetchone.return_value = _row()
    editor = "/app/quiz/42"
    draft = request(pilot, editor)
    form_csrf(draft, f"{editor}/publish")
    assert "Pubblica il quiz" in draft.body.decode()
    assert b'id="module-qr-title"' not in request(base, editor).body
    assert b'id="module-qr-title"' not in request(pilot, "/app/quiz/new").body
    assert request(base, f"{editor}/publish", fields={}).status == 404
    assert request(base, f"{editor}/qr.png").status == 404
    assert request(base, "/q/QUIZDEMO", actor=None).status == 404

    quiz_area.cursor.fetchone.return_value = {**_row(), "status": "attiva"}
    ready = request(pilot, editor)
    assert ready.status == 200 and b"Ripasso di prova" in ready.body
    assert b"di sola lettura" in ready.body and b"Salva le modifiche" not in ready.body
    assert b'href="/app/quiz/42/qr.pdf"' in ready.body and b'href="/q/QUIZDEMO"' in ready.body
    assert request(base, editor).status == 404
    quiz_area.conn.commit.assert_not_called()


@pytest.mark.integration
def test_author_can_share_and_reprint_a_read_only_quiz_on_postgresql(pg_area, monkeypatch):
    def pg():
        return psycopg.connect(pg_area.url, row_factory=dict_row)

    for module in (private_editor, public, publication, qr_files):
        monkeypatch.setattr(module, "pg", pg)
    monkeypatch.setattr(drafts, "new_slug", lambda: "QUIZDEMO")
    monkeypatch.setattr(csrf_core, "_secret", lambda: b"csrf-test-fixture")
    monkeypatch.setattr(auth_core, "_session_user_id", {"owner-fixture": 1, "other-fixture": 2}.get)
    monkeypatch.setattr(auth_core, "_load_user", lambda user_id: {"id": user_id, "role": "business"})
    enabled = {"quiz"}
    monkeypatch.setattr(private_editor.switches, "is_enabled", enabled.__contains__)
    app = FastAPI()
    app.state.app_base_url = "https://quiz.example.test"
    app.include_router(qr_workflow.router)
    app.include_router(public.router)

    new = "/app/quiz/new"
    saved = request(app, new, fields={**_form(), **form_csrf(request(app, new), new)})
    assert saved.status == 303
    editor = saved.headers[b"location"].decode().partition("?")[0]
    publish, preview, pdf, png = (f"{editor}/{suffix}" for suffix in ("publish", "preview", "qr.pdf", "qr.png"))
    scan = "/q/QUIZDEMO"
    draft = request(app, editor)
    assert f'href="{preview}"'.encode() in draft.body and pdf.encode() not in draft.body
    draft_token = form_csrf(draft, editor)
    answers = {"answer_1": "2", "answer_2": "1"}
    preview_page = request(app, preview)
    trial = request(app, preview, fields={**answers, **form_csrf(preview_page, preview)})
    assert trial.status == 200 and b"Risultato: 2 su 2" in trial.body
    assert request(app, scan, actor=None).status == 404 and request(app, pdf).status == 404
    assert request(app, publish, fields={}).status == 403
    other_token = form_csrf(request(app, new, actor="other-fixture"), new)
    assert request(app, publish, actor="other-fixture", fields=other_token).status == 404
    for _ in range(2):
        response = request(app, publish, fields=form_csrf(draft, publish))
        assert response.status == 303 and response.headers[b"location"] == editor.encode()

    list_page = request(app, "/app/quiz")
    assert f'href="{editor}"'.encode() in list_page.body and b"Pubblicato" in list_page.body
    other_list = request(app, "/app/quiz", actor="other-fixture")
    assert other_list.status == 200 and b"Ripasso di prova" not in other_list.body
    ready = request(app, editor)
    assert ready.status == 200 and f'href="{pdf}"'.encode() in ready.body
    assert b"Salva le modifiche" not in ready.body and b"Ripasso di prova" in ready.body
    assert request(app, editor, actor="other-fixture").status == 404
    assert request(app, editor, fields={**_form(), "quiz_title": "Tentativo modifica", **draft_token}).status == 404

    pdf_file = request(app, pdf)
    assert pdf_file.status == 200 and pdf_file.body.startswith(b"%PDF-")
    assert request(app, pdf, actor="other-fixture").status == 404
    original = request(app, png)
    assert original.status == 200 and original.body.startswith(b"\x89PNG\r\n\x1a\n")
    assert original.body == export_qr_ui._qr_png(f"https://quiz.example.test{scan}", 30, 600)
    assert request(app, png).body == original.body
    assert request(app, "/d/QUIZDEMO", actor=None).status == 404

    enabled.clear()
    assert request(app, editor).status == 404 and request(app, pdf).status == 404
    guest = request(app, scan, actor=None)
    assert guest.status == 200 and b"Tentativo modifica" not in guest.body and b"set-cookie" not in guest.headers
    assert b'name="quiz_q1_correct"' not in guest.body and b'name="answer_1"' in guest.body
    assert request(app, scan, actor=None, fields={"answer_1": "2"}).status == 422
    result = request(app, scan, actor=None, fields=answers)
    assert result.status == 200 and b"Risultato: 2 su 2" in result.body and b"set-cookie" not in result.headers
    assert pg_area.sql("SELECT owner_user_id, status, title, public_path, stats_level FROM qr_items") == [
        {"owner_user_id": 1, "status": "attiva", "title": "Ripasso di prova", "public_path": scan, "stats_level": "none"},
    ]
    assert pg_area.sql("SELECT count(*) AS n FROM credit_ledger") == [{"n": 0}]
    assert pg_area.sql("SELECT count(*) AS n FROM qr_scan_daily") == [{"n": 0}]
