"""QRFacile events · publication. """
from fastapi import Request
from fastapi.responses import RedirectResponse

from qrfacile_app.modules.events.app_ui import EDITOR
from qrfacile_app.modules.publication import publish_draft


async def publish_program(request: Request, draft_id: int) -> RedirectResponse:
    return await publish_draft(request, draft_id, editor=EDITOR, incomplete="Completa il programma prima di pubblicare.")
