"""QRFacile events · export ui. """
from fastapi import Request
from fastapi.responses import Response

from qrfacile_app.modules.events.app_ui import EDITOR
from qrfacile_app.modules.qr_files import published_qr_download


def event_qr_file(request: Request, draft_id: int, fmt: str) -> Response:
    return published_qr_download(request, draft_id, fmt, editor=EDITOR, unavailable="QR del programma non disponibile")
