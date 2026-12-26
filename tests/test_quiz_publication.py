"""Published Quiz accepts anonymous answers without any visitor writes."""
from __future__ import annotations

import asyncio
from copy import deepcopy
from unittest.mock import Mock

import pytest
from fastapi import HTTPException

from qrfacile_app.modules import private_editor, publication, public as resolver
from qrfacile_app.modules.menu.public import resolve_menu_qr
from qrfacile_app.modules.quiz.public import answer_quiz_qr, resolve_quiz_qr
from qrfacile_app.modules.quiz.publication import publish_quiz
from tests.test_menu_drafts import _request
from tests.test_module_public_resolver import REQUEST, _install
from tests.test_quiz_drafts import _row, quiz_area  # noqa: F401 - existing isolated author fixture


@pytest.fixture
def publish_area(quiz_area, monkeypatch):
    monkeypatch.setattr(publication, "pg", private_editor.pg)
    monkeypatch.setattr(publication, "require_csrf", quiz_area.csrf)
    return quiz_area


def test_publish_uses_owner_lock_and_keeps_quiz_address_on_repeat(publish_area):
    row = _row()
    before = deepcopy(row)
    publish_area.cursor.fetchone.return_value = row
    publish_area.cursor.rowcount = 1

    def persist(sql, _params):
        if sql.startswith("UPDATE qr_items SET status='attiva'"):
            row["status"] = "attiva"

    publish_area.cursor.execute.side_effect = persist
    request = _request({private_editor.CSRF_FIELD: "fixture"})
    first = asyncio.run(publish_quiz(request, 42))
    repeat = asyncio.run(publish_quiz(request, 42))
    assert first.status_code == repeat.status_code == 303
    assert first.headers["location"] == repeat.headers["location"] == "/q/QUIZDEMO"
    assert row == {**before, "status": "attiva"}
    lock, update, second_lock = publish_area.cursor.execute.call_args_list
    assert lock == second_lock and "FOR UPDATE" in lock.args[0]
    assert lock.args[1] == (42, 11, "quiz", "quiz")
    assert "status='bozza'" in update.args[0] and update.args[1][-4:] == (42, 11, "quiz", "quiz")
    publish_area.conn.commit.assert_called_once()


def test_unowned_or_incomplete_quiz_is_not_published(publish_area):
    publish_area.state["owner"] = 12
    publish_area.cursor.fetchone.return_value = None
    request = _request({private_editor.CSRF_FIELD: "fixture"})
    with pytest.raises(HTTPException) as missing:
        asyncio.run(publish_quiz(request, 42))
    assert missing.value.status_code == 404
    assert publish_area.cursor.execute.call_args.args[1] == (42, 12, "quiz", "quiz")

    publish_area.cursor.fetchone.return_value = {**_row(), "payload": {}}
    with pytest.raises(HTTPException) as incomplete:
        asyncio.run(publish_quiz(request, 42))
    assert incomplete.value.status_code == 422 and "Completa il quiz" in incomplete.value.detail
    publish_area.conn.commit.assert_not_called()


def _published():
    return {**_row(), "status": "attiva", "module": "quiz", "qr_type": "quiz", "stats_level": "detailed"}


def test_guest_view_hides_key_and_scores_using_saved_content_only(monkeypatch):
    store = _install(monkeypatch, {"QUIZDEMO": _published()})
    record = Mock()
    monkeypatch.setattr(resolver, "_record", record)
    view = resolve_quiz_qr(REQUEST, "QUIZDEMO")
    assert view.status_code == 200 and view.headers["cache-control"] == "no-store"
    html = view.body.decode()
    assert 'action="/q/QUIZDEMO"' in html and '<h1>Ripasso di prova</h1>' in html
    assert not any(value in html for value in ("Risposta corretta", "Anteprima privata", "<script", 'type="hidden"'))
    assert "set-cookie" not in view.headers

    answers = {"answer_1": "2", "answer_2": "3", "score": "2"}
    before = deepcopy(store)
    result = asyncio.run(answer_quiz_qr(_request(answers), "QUIZDEMO"))
    assert result.status_code == 200 and result.headers["cache-control"] == "no-store"
    html = result.body.decode()
    assert "Risultato: 1 su 2" in html and "Risposta corretta: Blu" in html
    assert 'href="/q/QUIZDEMO">Riprova il quiz</a>' in html
    assert "set-cookie" not in result.headers and store == before
    record.assert_not_called()


def test_incomplete_guest_answer_returns_accessible_error_on_the_same_quiz(monkeypatch):
    _install(monkeypatch, {"QUIZDEMO": _published()})
    response = asyncio.run(answer_quiz_qr(_request({"answer_1": "2"}), "QUIZDEMO"))
    assert response.status_code == 422
    html = response.body.decode()
    assert 'role="alert">Scegli una risposta per la domanda 2.' in html
    assert 'action="/q/QUIZDEMO"' in html and "Risposta corretta" not in html


@pytest.mark.parametrize("changes", [
    {"status": "bozza"}, {"status": "sospesa"}, {"module": "menu"}, {"qr_type": "external"}, {"payload": {}},
])
def test_guest_read_and_answer_require_active_complete_quiz(monkeypatch, changes):
    _install(monkeypatch, {"QUIZDEMO": {**_published(), **changes}})
    assert resolve_quiz_qr(REQUEST, "QUIZDEMO").status_code == 404
    response = asyncio.run(answer_quiz_qr(_request({"answer_1": "2", "answer_2": "1"}), "QUIZDEMO"))
    assert response.status_code == 404 and "Ripasso di prova" not in response.body.decode()


def test_link_beta_fallback_and_menu_do_not_resolve_a_quiz(monkeypatch):
    url = "https://listino.example.test/"
    beta = {"id": 1, "status": "attiva", "module": None, "qr_type": "external",
            "payload": {"url": url}, "stats_level": "none"}
    _install(monkeypatch, {"QUIZDEMO": _published(), "BETA": beta})
    assert resolve_menu_qr(REQUEST, "QUIZDEMO").status_code == 404
    assert resolver.resolve_module_qr(REQUEST, "QUIZDEMO").status_code == 404
    assert resolve_quiz_qr(REQUEST, "BETA").status_code == 404
    redirect = resolver.resolve_module_qr(REQUEST, "BETA")
    assert redirect.status_code == 302 and redirect.headers["location"] == url
