"""QRFacile quiz · qr workflow. """
from qrfacile_app.modules.public_qr_workflow import local_public_qr_router, public_qr_actions
from qrfacile_app.modules.quiz.app_ui import DRAFTS, ROOT, build_editor, score_preview
from qrfacile_app.modules.quiz.export_ui import quiz_qr_file
from qrfacile_app.modules.quiz.public import router as public
from qrfacile_app.modules.quiz.publication import publish_quiz

EDITOR = build_editor(
    detail_actions=public_qr_actions(root=ROOT, prefix=DRAFTS.prefix, title="QR del quiz",
                                     publish="Pubblica il quiz", open_qr="Apri il quiz"),
    show_published=True,
)
router = local_public_qr_router(EDITOR, public=public, publish=publish_quiz, download=quiz_qr_file)
router.add_api_route(f"{ROOT}/{{draft_id}}/preview", score_preview, methods=["POST"])
