"""QRFacile events · qr workflow. """
from fastapi import APIRouter

from qrfacile_app.modules.events.app_ui import DRAFTS, ROOT, build_editor
from qrfacile_app.modules.events.export_ui import event_qr_file
from qrfacile_app.modules.events.public import resolve_event_qr
from qrfacile_app.modules.events.publication import publish_program
from qrfacile_app.modules.public_qr_workflow import local_public_qr_router, public_qr_actions

EDITOR = build_editor(
    detail_actions=public_qr_actions(root=ROOT, prefix=DRAFTS.prefix, title="QR del programma",
                                     publish="Pubblica il programma", open_qr="Apri il programma"),
    edit_published=True,
)
reader = APIRouter()
reader.add_api_route(f"/{DRAFTS.prefix}/{{slug}}", resolve_event_qr, methods=["GET"])
router = local_public_qr_router(EDITOR, public=reader, publish=publish_program, download=event_qr_file)
