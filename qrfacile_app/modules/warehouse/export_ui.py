"""Owner's internal warehouse QR downloads; not an app route."""
from fastapi import Request
from fastapi.responses import Response

from qrfacile_app.modules.qr_files import published_qr_download
from qrfacile_app.modules.warehouse.app_ui import EDITOR


def warehouse_qr_file(request: Request, draft_id: int, fmt: str) -> Response:
    return published_qr_download(request, draft_id, fmt, editor=EDITOR, unavailable="QR della scheda non disponibile")
