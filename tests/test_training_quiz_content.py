"""Local training quiz: author fields, private trial and stateless scoring."""
from __future__ import annotations

import re
from copy import deepcopy

import pytest

from qrfacile_app.modules.content_types import CONTENT_TYPES, ContentError
from qrfacile_app.modules.content_types.training_quiz import TrainingQuizType
from qrfacile_app.modules.registry import MODULES


@pytest.fixture
def quiz():
    return TrainingQuizType()


def _form():
    return {
        "quiz_title": "  Ripasso di prova  ",
        "quiz_q1_prompt": "Quanti giorni ci sono in una settimana?",
        "quiz_q1_choice_1": "Cinque",
        "quiz_q1_choice_2": "Sette",
        "quiz_q1_choice_3": "Dieci",
        "quiz_q1_correct": "2",
        "quiz_q2_prompt": "Quale è un colore?",
        "quiz_q2_choice_1": "Blu",
        "quiz_q2_choice_2": "Carta",
        "quiz_q2_choice_3": "Tavolo",
        "quiz_q2_correct": "1",
    }


def test_author_keeps_question_and_choice_order(quiz):
    content = quiz.parse(_form(), {}, None, qr_item_id=0)
    assert content == {"title": "Ripasso di prova", "questions": [
        {"prompt": "Quanti giorni ci sono in una settimana?", "choices": ["Cinque", "Sette", "Dieci"], "correct": 2},
        {"prompt": "Quale è un colore?", "choices": ["Blu", "Carta", "Tavolo"], "correct": 1},
    ]}
    assert quiz.is_complete(content)
    assert not quiz.is_complete({"title": "Senza domande", "questions": []})


@pytest.mark.parametrize(("updates", "message"), [
    ({"quiz_title": ""}, "titolo del quiz"),
    ({"quiz_q1_prompt": ""}, "testo della domanda 1"),
    ({"quiz_q2_choice_3": ""}, "tre risposte per la domanda 2"),
    ({"quiz_q2_choice_2": "  blu  "}, "risposte diverse per la domanda 2"),
    ({"quiz_q1_correct": "4"}, "risposta corretta alla domanda 1"),
])
def test_editor_rejects_an_incomplete_or_ambiguous_question(quiz, updates, message):
    with pytest.raises(ContentError, match=message):
        quiz.parse({**_form(), **updates}, {}, None, qr_item_id=0)


def test_editor_has_unique_labels_and_restores_correct_answer_only_for_author(quiz):
    html = quiz.editor_html(quiz.parse(_form(), {}, None, qr_item_id=0))
    ids = re.findall(r'<(?:input|select)[^>]*\bid="([^"]+)"', html)
    labels = set(re.findall(r'<label for="([^"]+)"', html))
    assert len(set(ids)) == len(ids) == 1 + 12 * 5 and set(ids) == labels
    assert '<details open>' in html and "Aggiungi domanda 3" in html
    assert '<option value="2" selected>' in html


def test_private_attempt_is_identical_for_different_answer_keys(quiz):
    values = {**_form(), "quiz_q1_prompt": "Testo <b>di prova</b>"}
    content = quiz.parse(values, {}, None, qr_item_id=0)
    another_key = deepcopy(content)
    another_key["questions"][0]["correct"] = 1
    kwargs = {"submit_href": "/prova/risultato", "return_href": "/app/quiz/new"}
    preview = quiz.preview_response(content, **kwargs)
    assert preview.body == quiz.preview_response(another_key, **kwargs).body
    assert preview.headers["cache-control"] == "no-store" and preview.headers["x-robots-tag"] == "noindex"
    html = preview.body.decode()
    assert 'action="/prova/risultato"' in html and html.count('type="radio"') == 6
    assert "Testo &lt;b&gt;di prova&lt;/b&gt;" in html and "Testo <b>di prova</b>" not in html
    assert " checked" not in html and "<script" not in html and 'type="hidden"' not in html


def test_score_is_calculated_from_saved_answers_not_extra_post_fields(quiz):
    content = quiz.parse(_form(), {}, None, qr_item_id=0)
    submitted = {"answer_1": "2", "answer_2": "3", "score": "2", "correct": "3"}
    assert quiz.grade(content, submitted) == (True, False)
    assert quiz.grade(content, {"answer_1": "2", "answer_2": "1"}) == (True, True)
    result = quiz.result_response(content, submitted, return_href="/app/quiz/new").body.decode()
    assert "Risultato: 1 su 2" in result and "Risposta corretta: Blu" in result
    assert "Nessuna risposta è stata salvata." in result
    assert content == quiz.parse(_form(), {}, None, qr_item_id=0)


@pytest.mark.parametrize("submitted", [{"answer_1": "2"}, {"answer_1": "2", "answer_2": "9"}])
def test_finish_requires_one_valid_choice_per_question(quiz, submitted):
    content = quiz.parse(_form(), {}, None, qr_item_id=0)
    with pytest.raises(ContentError, match="risposta per la domanda 2"):
        quiz.grade(content, submitted)


def test_quiz_is_not_registered_as_a_live_module_or_link_type(quiz):
    assert "quiz" not in MODULES and quiz.key not in CONTENT_TYPES
