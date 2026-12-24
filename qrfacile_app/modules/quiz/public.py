"""QRFacile quiz · public. """
from fastapi import APIRouter, Request
from fastapi.responses import Response
from starlette.concurrency import run_in_threadpool

from qrfacile_app.modules.content_types.base import ContentError
from qrfacile_app.modules.content_types.training_quiz import MAX_QUESTIONS, QUIZ_PREFIX, TrainingQuizType
from qrfacile_app.modules.drafts import valid_module_slug
from qrfacile_app.modules.public import not_found, published_module_content, resolve_module_qr

_QUIZ = TrainingQuizType()
_QUIZ_TYPES = {_QUIZ.key: _QUIZ}
router = APIRouter(prefix=f"/{QUIZ_PREFIX}")


@router.get("/{slug}")
def resolve_quiz_qr(request: Request, slug: str) -> Response:
    if not valid_module_slug(slug):
        return not_found()
    return resolve_module_qr(request, slug, module="quiz", content_types=_QUIZ_TYPES)


@router.post("/{slug}")
async def answer_quiz_qr(request: Request, slug: str) -> Response:
    if not valid_module_slug(slug):
        return not_found()
    resolved = await run_in_threadpool(published_module_content, slug, module="quiz", content_types=_QUIZ_TYPES)
    if resolved is None:
        return not_found()
    _, _, content = resolved
    async with request.form(max_files=0, max_fields=MAX_QUESTIONS) as answers:
        try:
            return _QUIZ.public_result(content, answers, slug=slug)
        except ContentError as exc:
            return _QUIZ.public_response(content, slug=slug, error=str(exc))
