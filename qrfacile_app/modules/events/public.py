"""QRFacile events · public. """
from fastapi import Request
from fastapi.responses import Response

from qrfacile_app.modules.content_types.event_program import EventProgramType
from qrfacile_app.modules.drafts import valid_module_slug
from qrfacile_app.modules.public import not_found, resolve_module_qr

_PROGRAM = EventProgramType()
_EVENT_TYPES = {_PROGRAM.key: _PROGRAM}


def resolve_event_qr(request: Request, slug: str) -> Response:
    if not valid_module_slug(slug):
        return not_found()
    return resolve_module_qr(request, slug, module="events", content_types=_EVENT_TYPES)
