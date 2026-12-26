"""Stateless authoring and responses for a short training quiz."""
from __future__ import annotations

from qrfacile_app.modules.content_types.base import ContentError, bounded_text
from qrfacile_app.modules.content_types.page import draft_preview_page, field, public_page
from qrfacile_app.ui_shell import esc

MAX_QUESTIONS = 12
MAX_TITLE = 80
MAX_PROMPT = 200
MAX_CHOICE = 100
CHOICE_VALUES = ("1", "2", "3")
QUIZ_PREFIX = "q"


def _distinct(choices: list[str]) -> bool:
    return len({choice.strip().casefold() for choice in choices}) == len(CHOICE_VALUES)


class TrainingQuizType:
    key = "training_quiz"
    label = "Quiz/Formazione"

    def editor_values(self, form) -> dict:
        questions = []
        for index in range(1, MAX_QUESTIONS + 1):
            prefix = f"quiz_q{index}"
            questions.append({
                "prompt": form.get(f"{prefix}_prompt") or "",
                "choices": [form.get(f"{prefix}_choice_{value}") or "" for value in CHOICE_VALUES],
                "correct": form.get(f"{prefix}_correct") or "",
            })
        return {"title": form.get("quiz_title") or "", "questions": questions}

    def parse(self, form, files, previous, *, qr_item_id):
        values = self.editor_values(form)
        title = bounded_text(values["title"], MAX_TITLE, "titolo del quiz")
        if not title:
            raise ContentError("Indica il titolo del quiz.")
        questions = []
        for index, question in enumerate(values["questions"], start=1):
            prompt = bounded_text(question["prompt"], MAX_PROMPT, f"testo della domanda {index}")
            choices = [
                bounded_text(choice, MAX_CHOICE, f"risposta {number} della domanda {index}")
                for number, choice in enumerate(question["choices"], start=1)
            ]
            correct = question["correct"]
            if not (prompt or any(choices) or correct):
                continue
            if not prompt:
                raise ContentError(f"Indica il testo della domanda {index}.")
            if not all(choices):
                raise ContentError(f"Inserisci tre risposte per la domanda {index}.")
            if not _distinct(choices):
                raise ContentError(f"Inserisci risposte diverse per la domanda {index}.")
            if correct not in CHOICE_VALUES:
                raise ContentError(f"Scegli la risposta corretta alla domanda {index}.")
            questions.append({"prompt": prompt, "choices": choices, "correct": int(correct)})
        if not questions:
            raise ContentError("Inserisci almeno una domanda con le sue risposte.")
        return {"title": title, "questions": questions}

    def is_complete(self, content: dict) -> bool:
        title, questions = content.get("title"), content.get("questions")
        if not isinstance(title, str) or not title.strip() or not isinstance(questions, list):
            return False
        if not 1 <= len(questions) <= MAX_QUESTIONS:
            return False
        for question in questions:
            if not isinstance(question, dict):
                return False
            prompt, choices, correct = question.get("prompt"), question.get("choices"), question.get("correct")
            if not isinstance(prompt, str) or not prompt.strip() or not isinstance(choices, list):
                return False
            if (len(choices) != len(CHOICE_VALUES)
                    or any(not isinstance(choice, str) or not choice.strip() for choice in choices)
                    or not _distinct(choices)):
                return False
            if type(correct) is not int or not 1 <= correct <= len(CHOICE_VALUES):
                return False
        return True

    def editor_html(self, content: dict | None) -> str:
        content = content or {}
        questions = content.get("questions") or []
        parts = [field("quiz_title", "Titolo del quiz", content.get("title", ""), maxlength=MAX_TITLE)]
        for index in range(1, MAX_QUESTIONS + 1):
            prefix = f"quiz_q{index}"
            question = questions[index - 1] if index <= len(questions) else {}
            choices = question.get("choices") or []
            group = [
                f'<fieldset style="min-width:0"><legend>Domanda {index}</legend>',
                field(f"{prefix}_prompt", "Testo della domanda", question.get("prompt", ""), maxlength=MAX_PROMPT),
            ]
            for number in range(1, len(CHOICE_VALUES) + 1):
                value = choices[number - 1] if number <= len(choices) else ""
                group.append(field(f"{prefix}_choice_{number}", f"Risposta {number}", value, maxlength=MAX_CHOICE))
            options = "".join(
                f'<option value="{number}"{" selected" if str(question.get("correct")) == str(number) else ""}>'
                f'Risposta {number}</option>'
                for number in range(1, len(CHOICE_VALUES) + 1)
            )
            group.append(f'<div><label for="quiz-correct-{index}">Risposta corretta</label>'
                         f'<select id="quiz-correct-{index}" class="input" name="{prefix}_correct">'
                         f'<option value="">Scegli</option>{options}</select></div></fieldset>')
            editor = "".join(group)
            if index > 1:
                filled = question.get("prompt") or any(choices) or question.get("correct")
                open_attr = " open" if filled else ""
                editor = f"<details{open_attr}><summary>Aggiungi domanda {index} (facoltativa)</summary>{editor}</details>"
            parts.append(editor)
        return "".join(parts)

    def _require_complete(self, content: dict) -> None:
        if not self.is_complete(content):
            raise ContentError("Completa il quiz prima di provarlo.")

    def _question_form(
        self, content: dict, *, submit_href: str, controls_html: str = "", error: str = "",
    ) -> str:
        self._require_complete(content)
        parts = [
            f'<div style="overflow-wrap:anywhere"><h1>{esc(content["title"])}</h1>',
            '<p>Scegli una risposta per ogni domanda.</p>',
            f'<p role="alert">{esc(error)}</p>' if error else "",
            f'<form method="post" action="{esc(submit_href)}">',
            controls_html,
        ]
        for index, question in enumerate(content["questions"], start=1):
            parts.append(f'<fieldset style="min-width:0;margin:0 0 12px">'
                         f'<legend>{index}. {esc(question["prompt"])}</legend>')
            for number, choice in enumerate(question["choices"], start=1):
                control = f"quiz-answer-{index}-{number}"
                parts.append(
                    f'<label for="{control}" style="display:flex;align-items:flex-start;gap:8px;padding:4px 0">'
                    f'<input id="{control}" type="radio" name="answer_{index}" value="{number}" required>'
                    f'<span style="min-width:0">{esc(choice)}</span></label>'
                )
            parts.append("</fieldset>")
        parts.append('<button class="button" type="submit">Verifica le risposte</button></form></div>')
        return "".join(parts)

    def preview_response(self, content: dict, *, submit_href: str, return_href: str, controls_html: str = ""):
        return draft_preview_page(
            content["title"], self._question_form(content, submit_href=submit_href, controls_html=controls_html),
            return_href=return_href,
            note="Anteprima privata. Le risposte non vengono salvate.",
        )

    def public_response(self, content: dict, *, slug: str, error: str = ""):
        body = self._question_form(content, submit_href=f"/{QUIZ_PREFIX}/{slug}", error=error)
        response = public_page(content["title"], body)
        if error:
            response.status_code = 422
        return response

    def grade(self, content: dict, answers) -> tuple[bool, ...]:
        self._require_complete(content)
        results = []
        for index, question in enumerate(content["questions"], start=1):
            selected = answers.get(f"answer_{index}")
            if selected not in CHOICE_VALUES:
                raise ContentError(f"Scegli una risposta per la domanda {index}.")
            results.append(int(selected) == question["correct"])
        return tuple(results)

    def _result(self, content: dict, answers) -> tuple[str, str]:
        results = self.grade(content, answers)
        heading = f"Risultato: {sum(results)} su {len(results)}"
        parts = [f'<div style="overflow-wrap:anywhere"><h1>{heading}</h1><ol>']
        for question, correct in zip(content["questions"], results, strict=True):
            feedback = "Giusta" if correct else "Da rivedere"
            answer = question["choices"][question["correct"] - 1]
            parts.append(f'<li><h2>{esc(question["prompt"])}</h2><p>{feedback}. Risposta corretta: {esc(answer)}</p></li>')
        parts.append("</ol></div>")
        return heading, "".join(parts)

    def result_response(self, content: dict, answers, *, return_href: str):
        heading, body = self._result(content, answers)
        return draft_preview_page(
            heading, body, return_href=return_href,
            note="Risultato di prova. Nessuna risposta è stata salvata.",
        )

    def public_result(self, content: dict, answers, *, slug: str):
        heading, body = self._result(content, answers)
        return public_page(
            heading, body + f'<a class="button" href="/{QUIZ_PREFIX}/{esc(slug)}">Riprova il quiz</a>',
        )
