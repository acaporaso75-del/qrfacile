"""Event agenda preview without registration, calendar changes or database writes."""
from __future__ import annotations

import re
from copy import deepcopy

import pytest

from qrfacile_app.modules.content_types import CONTENT_TYPES, ContentError
from qrfacile_app.modules.content_types.event_program import EventProgramType
from qrfacile_app.modules.registry import MODULES


@pytest.fixture
def agenda():
    return EventProgramType()


def _form():
    return {
        "event_title": "  Festa delle associazioni  ",
        "event_start": "2026-12-20T09:00",
        "event_end": "2026-12-21T18:00",
        "event_place": "Sala civica",
        "event_text": "Incontri aperti al pubblico",
        "agenda_1_title": "Laboratorio",
        "agenda_1_start": "2026-12-21T11:00",
        "agenda_1_room": "Sala blu",
        "agenda_2_title": "Benvenuto",
        "agenda_2_start": "2026-12-20T09:00",
    }


def test_program_orders_sessions_with_a_stable_order_at_the_same_time(agenda):
    fields = {**_form(), "agenda_3_title": "Accoglienza", "agenda_3_start": "2026-12-20T09:00"}
    content = agenda.parse(fields, {}, None, qr_item_id=0)
    assert content == {
        "title": "Festa delle associazioni",
        "start": "2026-12-20T09:00",
        "end": "2026-12-21T18:00",
        "place": "Sala civica",
        "text": "Incontri aperti al pubblico",
        "sessions": [
            {"title": "Benvenuto", "start": "2026-12-20T09:00", "room": ""},
            {"title": "Accoglienza", "start": "2026-12-20T09:00", "room": ""},
            {"title": "Laboratorio", "start": "2026-12-21T11:00", "room": "Sala blu"},
        ],
    }
    assert agenda.is_complete(content)


@pytest.mark.parametrize(("updates", "message"), [
    ({"event_title": ""}, "nome dell'evento"),
    ({"event_start": ""}, "data e ora di inizio"),
    ({"event_end": "2026-12-20T08:00"}, "dopo l'inizio"),
    ({"agenda_1_title": "  "}, "titolo dell'appuntamento 1"),
    ({"agenda_1_start": ""}, "data e ora dell'appuntamento 1"),
    ({"agenda_1_start": "2026-12-32T12:00"}, "non valide per l'appuntamento 1"),
    ({"agenda_2_start": "2026-12-20T08:59"}, "appuntamento 2 è fuori"),
    ({"agenda_1_start": "2026-12-21T18:00"}, "appuntamento 1 è fuori"),
])
def test_program_rejects_missing_or_out_of_range_fields(agenda, updates, message):
    with pytest.raises(ContentError, match=message):
        agenda.parse({**_form(), **updates}, {}, None, qr_item_id=0)


def test_program_requires_a_session_but_allows_an_event_without_a_fixed_end(agenda):
    fields = {key: value for key, value in _form().items() if key.startswith("event_")}
    with pytest.raises(ContentError, match="almeno un appuntamento"):
        agenda.parse(fields, {}, None, qr_item_id=0)
    fields.update(event_end="", agenda_1_title="Primo incontro", agenda_1_start="2026-12-21T09:00")
    assert agenda.is_complete(agenda.parse(fields, {}, None, qr_item_id=0))


def test_invalid_form_preserves_session_titles_and_expands_only_filled_groups(agenda):
    fields = {**_form(), "agenda_2_start": ""}
    html = agenda.editor_html(agenda.editor_values(fields))
    ids = re.findall(r'<(?:input|textarea)[^>]*\bid="([^"]+)"', html)
    labels = set(re.findall(r'<label for="([^"]+)"', html))
    assert len(set(ids)) == len(ids) == 5 + 12 * 3 + 1 and set(ids) == labels
    assert '<details open><summary>Aggiungi appuntamento 2</summary>' in html
    assert '<details><summary>Aggiungi appuntamento 3</summary>' in html
    assert 'value="Benvenuto"' in html and 'value="2026-12-21T11:00"' in html


def test_preview_is_chronological_readable_and_does_not_expose_link_actions(agenda):
    fields = {**_form(), "agenda_2_title": "<b>Benvenuto</b>", "event_link": "https://example.test/ticket"}
    content = agenda.parse(fields, {}, None, qr_item_id=0)
    before = deepcopy(content)
    preview = agenda.draft_response(content, return_href="/app/events/new")
    html = preview.body.decode()
    assert html.index("&lt;b&gt;Benvenuto&lt;/b&gt;") < html.index("Laboratorio")
    assert '<time datetime="2026-12-20T09:00">20/12/2026 09:00</time>' in html
    assert "Sala: Sala blu" in html and "Anteprima privata" in html
    assert not any(token in html for token in ("<b>Benvenuto</b>", "<script", "evento.ics", "example.test", "Segnala contenuto"))
    assert preview.headers["cache-control"] == "no-store" and preview.headers["x-robots-tag"] == "noindex"
    assert "set-cookie" not in preview.headers and content == before


def test_incomplete_stored_program_is_not_rendered(agenda):
    content = agenda.parse(_form(), {}, None, qr_item_id=0)
    content["sessions"][0]["start"] = "ora sconosciuta"
    assert not agenda.is_complete(content)
    with pytest.raises(ContentError, match="Completa il programma"):
        agenda.draft_response(content, return_href="/app/events/new")


def test_event_program_does_not_change_what_link_can_offer(agenda):
    assert agenda.key not in CONTENT_TYPES and "events" not in MODULES
    assert 'name="event_link"' in CONTENT_TYPES["event"].editor_html(None)
    assert 'name="event_link"' not in agenda.editor_html(None)
