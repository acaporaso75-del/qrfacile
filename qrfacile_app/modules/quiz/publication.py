"""QRFacile quiz · publication. """
from fastapi import Request
from fastapi.responses import RedirectResponse

from qrfacile_app.modules.publication import publish_draft
from qrfacile_app.modules.quiz.app_ui import EDITOR


async def publish_quiz(request: Request, draft_id: int) -> RedirectResponse:
    return await publish_draft(request, draft_id, editor=EDITOR, incomplete="Completa il quiz prima di pubblicare.")
