"""An Event agenda becomes publicly readable only after owner publication."""
from __future__ import annotations

import asyncio
from copy import deepcopy
from unittest.mock import Mock

import pytest
from fastapi import HTTPException

from qrfacile_app.modules import private_editor, public as resolver, publication
from qrfacile_app.modules.events.public import resolve_event_qr
from qrfacile_app.modules.events.publication import publish_program
from qrfacile_app.modules.menu.public import resolve_menu_qr
from qrfacile_app.modules.quiz.public import resolve_quiz_qr
from tests.test_event_drafts import _row, events_area  # noqa: F401 - existing isolated author fixture
from tests.test_menu_drafts import _request
from tests.test_module_public_resolver import REQUEST, _install


@pytest.fixture
def publish_area(events_area, monkeypatch):
    monkeypatch.setattr(publication, "pg", private_editor.pg)
    monkeypatch.setattr(publication, "require_csrf", events_area.csrf)
    return events_area


def test_publish_complete_program_once_at_its_existing_address(publish_area):
    row = _row()
    before = deepcopy(row)
    publish_area.cursor.fetchone.return_value = row
    publish_area.cursor.rowcount = 1

    def persist(sql, _params):
        if sql.startswith("UPDATE qr_items SET status='attiva'"):
            row["status"] = "attiva"

    publish_area.cursor.execute.side_effect = persist
    request = _request({private_editor.CSRF_FIELD: "fixture"})
    first = asyncio.run(publish_program(request, 42))
    repeat = asyncio.run(publish_program(request, 42))
    assert first.status_code == repeat.status_code == 303
    assert first.headers["location"] == repeat.headers["location"] == "/a/AGENDA42"
    assert row == {**before, "status": "attiva"}
    lock, update, second_lock = publish_area.cursor.execute.call_args_list
    assert lock == second_lock and "FOR UPDATE" in lock.args[0]
    assert lock.args[1] == (42, 11, "events", "events")
    assert "status='bozza'" in update.args[0] and update.args[1][-4:] == (42, 11, "events", "events")
    assert "slug" not in update.args[0] and "payload" not in update.args[0]
    publish_area.connection.commit.assert_called_once()


@pytest.mark.parametrize(("row", "status"), [
    (None, 404), ({**_row(), "status": "sospesa"}, 404), ({**_row(), "payload": {}}, 422),
])
def test_publication_refuses_unowned_suspended_or_incomplete_program(publish_area, row, status):
    publish_area.cursor.fetchone.return_value = row
    with pytest.raises(HTTPException) as denied:
        asyncio.run(publish_program(_request({private_editor.CSRF_FIELD: "fixture"}), 42))
    assert denied.value.status_code == status
    publish_area.cursor.execute.assert_called_once()
    publish_area.connection.commit.assert_not_called()


def _published():
    return {**_row(), "status": "attiva", "module": "events", "qr_type": "events", "stats_level": "detailed"}


def test_published_agenda_is_readable_without_tracking_or_private_controls(monkeypatch):
    store = _install(monkeypatch, {"AGENDA42": _published()})
    record = Mock()
    monkeypatch.setattr(resolver, "_record", record)
    before = deepcopy(store)
    response = resolve_event_qr(REQUEST, "AGENDA42")
    html = response.body.decode()
    assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
    assert "set-cookie" not in response.headers and store == before
    assert "<h1>Festa delle associazioni</h1>" in html and "Sala: Sala blu" in html
    assert html.index("Benvenuto") < html.index("Laboratorio")
    assert "<time " in html and "Anteprima privata" not in html and "evento.ics" not in html
    assert "<script" not in html and "/app/events/" not in html
    record.assert_not_called()


@pytest.mark.parametrize("changes", [
    {"status": "bozza"}, {"status": "sospesa"}, {"module": "quiz"}, {"qr_type": "external"}, {"payload": {}},
])
def test_guest_get_requires_an_active_complete_event_program(monkeypatch, changes):
    _install(monkeypatch, {"AGENDA42": {**_published(), **changes}})
    response = resolve_event_qr(REQUEST, "AGENDA42")
    assert response.status_code == 404 and "Festa delle associazioni" not in response.body.decode()


def test_event_reader_does_not_intercept_a_printed_link_or_other_module(monkeypatch):
    url = "https://listino.example.test/"
    beta = {"id": 1, "status": "attiva", "module": None, "qr_type": "external",
            "payload": {"url": url}, "stats_level": "none"}
    _install(monkeypatch, {"AGENDA42": _published(), "BETA": beta})
    assert resolve_event_qr(REQUEST, "BETA").status_code == 404
    assert resolve_menu_qr(REQUEST, "AGENDA42").status_code == 404
    assert resolve_quiz_qr(REQUEST, "AGENDA42").status_code == 404
    assert resolver.resolve_module_qr(REQUEST, "AGENDA42").status_code == 404
    redirect = resolver.resolve_module_qr(REQUEST, "BETA")
    assert redirect.status_code == 302 and redirect.headers["location"] == url
