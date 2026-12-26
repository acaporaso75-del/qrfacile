"""Private Quiz drafts and unsaved author trials."""
from dataclasses import replace

from fastapi import Request
from fastapi.responses import Response

from qrfacile_app.csrf_core import csrf_input
from qrfacile_app.modules.content_types.base import ContentError
from qrfacile_app.modules.content_types.training_quiz import QUIZ_PREFIX, TrainingQuizType
from qrfacile_app.modules.drafts import ModuleDrafts
from qrfacile_app.modules.private_editor import DetailActions, EditorCopy, PrivateEditor, checked_fields

ROOT = "/app/quiz"
QUIZ = TrainingQuizType()
DRAFTS = ModuleDrafts("quiz", QUIZ_PREFIX, QUIZ.key)


def _trial(request: Request, content: dict, return_href: str) -> Response:
    return QUIZ.preview_response(
        content, submit_href=f"{return_href}/preview", return_href=return_href,
        controls_html=csrf_input(request),
    )


_COPY = EditorCopy(
    module="QRFacile Quiz/Formazione", collection="I miei quiz", empty="Non hai ancora quiz.",
    create="Crea un quiz", draft="Bozza del quiz", preview="Prova il quiz",
    back="Torna ai quiz", missing="Quiz non trovato", published="Quiz pubblicato",
    published_note="Il quiz pubblicato è di sola lettura. Usa il QR per condividerlo.",
)


def build_editor(*, detail_actions: DetailActions | None = None, show_published: bool = False) -> PrivateEditor:
    drafts = replace(DRAFTS, show_published=True) if show_published else DRAFTS
    return PrivateEditor(root=ROOT, drafts=drafts, content=QUIZ, copy=_COPY,
                         preview=_trial, detail_actions=detail_actions)


EDITOR = build_editor()
router = EDITOR.router


@router.post("/{draft_id}/preview")
async def score_preview(request: Request, draft_id: int) -> Response:
    user = EDITOR.owner(request)
    answers = await checked_fields(request)
    content = EDITOR.read_preview(user, draft_id)
    return_href = f"{ROOT}/{draft_id}"
    try:
        return QUIZ.result_response(content, answers, return_href=return_href)
    except ContentError as exc:
        return EDITOR.render(user, "Anteprima del quiz",
                             f'<p><a href="{return_href}/preview">Riprova l’anteprima</a></p>', error=str(exc))
