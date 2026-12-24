"""The quiz reuses the owner editor; author trials never persist answers."""
from __future__ import annotations

import asyncio
import json
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import Mock

import psycopg
import pytest
from fastapi import HTTPException
from psycopg.rows import dict_row

from qrfacile_app.modules import drafts, private_editor
from qrfacile_app.modules.quiz import app_ui
from tests.test_link_app_area import area as pg_area  # noqa: F401 - isolated PostgreSQL fixture
from tests.test_menu_drafts import _request
from tests.test_training_quiz_content import _form


@pytest.fixture
def quiz_area(monkeypatch):
    state = {"enabled": True, "owner": 11}
    cursor = Mock()
    conn = SimpleNamespace(cursor=lambda **_: nullcontext(cursor), commit=Mock())
    auth = Mock(side_effect=lambda *_: {"id": state["owner"], "role": "business", "email": ""})
    csrf = Mock()
    monkeypatch.setattr(private_editor.switches, "is_enabled", lambda key: key == "quiz" and state["enabled"])
    monkeypatch.setattr(private_editor, "require_any_role", auth)
    monkeypatch.setattr(private_editor, "require_csrf", csrf)
    monkeypatch.setattr(private_editor, "pg", lambda: nullcontext(conn))
    monkeypatch.setattr(private_editor, "csrf_input", lambda _: "")
    monkeypatch.setattr(app_ui, "csrf_input", lambda _: '<input type="hidden" name="csrf_token" value="fixture">')
    monkeypatch.setattr(drafts, "new_slug", lambda: "QUIZDEMO")
    return SimpleNamespace(state=state, cursor=cursor, auth=auth, conn=conn, csrf=csrf)


def _row():
    content = app_ui.QUIZ.parse(_form(), {}, None, qr_item_id=0)
    return {"id": 42, "title": content["title"], "status": "bozza", "slug": "QUIZDEMO",
            "payload": {"type": app_ui.QUIZ.key, "content": {app_ui.QUIZ.key: content}}}


def test_quiz_is_off_before_authentication_and_storage(quiz_area):
    quiz_area.state["enabled"] = False
    with pytest.raises(HTTPException) as missing:
        app_ui.EDITOR.new_get(_request())
    assert missing.value.status_code == 404
    quiz_area.auth.assert_not_called()
    quiz_area.cursor.execute.assert_not_called()


def test_saved_quiz_is_an_owner_scoped_draft_in_the_shared_qr_items(quiz_area):
    quiz_area.cursor.fetchone.return_value = {"id": 42}
    request = _request({**_form(), private_editor.CSRF_FIELD: "fixture"})
    response = asyncio.run(app_ui.EDITOR.new_post(request))
    assert response.status_code == 303 and response.headers["location"] == "/app/quiz/42?salvata=1"
    quiz_area.csrf.assert_called_once_with(request, "fixture")
    sql, params = quiz_area.cursor.execute.call_args.args
    assert "INSERT INTO qr_items" in sql and "'bozza'" in sql and "'none'" in sql
    assert params[:6] == (11, "quiz", "quiz", "QUIZDEMO", "Ripasso di prova", "/q/QUIZDEMO")
    assert json.loads(params[6]) == _row()["payload"]
    quiz_area.conn.commit.assert_called_once()


def test_incomplete_author_edit_keeps_text_without_saving(quiz_area):
    fields = {**_form(), "quiz_q1_choice_3": ""}
    response = asyncio.run(app_ui.EDITOR.new_post(_request(fields)))
    assert response.status_code == 422 and "tre risposte per la domanda 1" in response.body.decode()
    assert 'value="Sette"' in response.body.decode() and '<option value="2" selected>' in response.body.decode()
    quiz_area.cursor.execute.assert_not_called()


def test_owner_can_reopen_preview_and_grade_without_writes(quiz_area):
    quiz_area.cursor.fetchall.return_value = [_row()]
    quiz_area.cursor.fetchone.return_value = _row()
    assert 'href="/app/quiz/42"' in app_ui.EDITOR.list_get(_request()).body.decode()
    assert 'value="Sette"' in app_ui.EDITOR.edit_get(_request(), 42).body.decode()
    preview = app_ui.EDITOR.preview_get(_request(), 42)
    assert 'action="/app/quiz/42/preview"' in preview.body.decode()
    assert 'name="csrf_token"' in preview.body.decode() and 'name="quiz_q1_correct"' not in preview.body.decode()
    attempt = {"answer_1": "2", "answer_2": "3", "score": "2", private_editor.CSRF_FIELD: "fixture"}
    result = asyncio.run(app_ui.score_preview(_request(attempt), 42))
    assert "Risultato: 1 su 2" in result.body.decode() and result.headers["cache-control"] == "no-store"
    assert all(call.args[0].strip().startswith("SELECT") for call in quiz_area.cursor.execute.call_args_list)
    quiz_area.conn.commit.assert_not_called()


def test_scoring_requires_csrf_even_though_it_does_not_save(quiz_area):
    quiz_area.csrf.side_effect = HTTPException(403, "Richiesta non valida")
    with pytest.raises(HTTPException) as rejected:
        asyncio.run(app_ui.score_preview(_request({"answer_1": "2"}), 42))
    assert rejected.value.status_code == 403
    quiz_area.cursor.execute.assert_not_called()


def test_other_account_cannot_edit_or_score_the_saved_quiz(quiz_area):
    quiz_area.state["owner"] = 12
    quiz_area.cursor.fetchone.return_value = None
    quiz_area.cursor.rowcount = 0
    with pytest.raises(HTTPException) as missing:
        asyncio.run(app_ui.score_preview(_request({"answer_1": "2", "answer_2": "1"}), 42))
    assert missing.value.status_code == 404
    assert quiz_area.cursor.execute.call_args.args[1] == (42, 12, "quiz", "quiz", False)
    with pytest.raises(HTTPException) as missing:
        asyncio.run(app_ui.EDITOR.edit_post(_request(_form()), 42))
    assert missing.value.status_code == 404
    assert quiz_area.cursor.execute.call_args.args[1][-5:] == (42, 12, "quiz", "quiz", False)
    quiz_area.conn.commit.assert_not_called()


@pytest.mark.integration
def test_quiz_draft_round_trip_in_shared_qr_items(pg_area):
    store = app_ui.DRAFTS
    content = app_ui.QUIZ.parse(_form(), {}, None, qr_item_id=0)
    with psycopg.connect(pg_area.url, row_factory=dict_row) as conn, conn.cursor() as cur:
        draft_id = store.create(cur, 1, content)
        row = store.get(cur, 1, draft_id)
        assert row and store.content(row) == content
        assert store.get(cur, 2, draft_id) is None
        assert not store.update(cur, 2, draft_id, content)
        assert store.update(cur, 1, draft_id, {**content, "title": "Quiz aggiornato"})
        updated = store.get(cur, 1, draft_id)
        assert updated and updated["status"] == "bozza" and updated["slug"] == row["slug"]
        candidate = store.get_for_publication(cur, 1, draft_id)
        assert candidate and store.content(candidate) == store.content(updated)
        assert not store.mark_published(cur, 2, draft_id)
        assert store.mark_published(cur, 1, draft_id)
        assert not store.mark_published(cur, 1, draft_id)
        published = store.get_published(cur, 1, draft_id)
        assert published and published["slug"] == row["slug"] and published["payload"] == updated["payload"]
        assert not store.update(cur, 1, draft_id, content)
        assert cur.execute("SELECT COUNT(*) AS n FROM credit_ledger").fetchone()["n"] == 0
