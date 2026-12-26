"""QRFacile warehouse · qr workflow. """
from fastapi import Request

from qrfacile_app.csrf_core import csrf_input
from qrfacile_app.modules.warehouse.app_ui import DRAFTS, ROOT, build_editor
from qrfacile_app.modules.warehouse.export_ui import warehouse_qr_file
from qrfacile_app.modules.warehouse.internal_qr import open_internal_qr, prepare_internal_qr


def _controls(request: Request, draft_id: int, slug: str, ready: bool) -> str:
    detail = f"{ROOT}/{draft_id}"
    if ready:
        body = f"""
        <p class="p">Il codice apre la scheda solo nel tuo account.</p>
        <div class="row">
          <a class="btn btn-primary" href="{detail}/stock">Giacenza e movimenti</a>
          <a class="btn" href="{detail}/qr.pdf">Scarica QR interno PDF A4</a>
          <a class="btn" href="{detail}/qr.png">Scarica QR interno PNG</a>
          <a class="btn" href="{detail}/qr.svg">Scarica QR interno SVG</a>
          <a class="btn" href="/{DRAFTS.prefix}/{slug}">Apri QR interno</a>
        </div>
        """
    else:
        body = f"""
        <p class="p">Il QR userà la scheda salvata e si aprirà solo nel tuo account.</p>
        <form method="post" action="{detail}/prepare">
          {csrf_input(request)}
          <button class="btn" type="submit">Prepara il QR interno</button>
        </form>
        """
    return (
        '<section class="card" aria-labelledby="warehouse-qr-title">'
        '<h2 class="h2" id="warehouse-qr-title">QR interno</h2>' + body + "</section>"
    )


EDITOR = build_editor(detail_actions=_controls)
router = EDITOR.router
router.add_api_route("/{draft_id}/prepare", prepare_internal_qr, methods=["POST"])
router.add_api_route("/qr/{slug}", open_internal_qr, methods=["GET"])
router.add_api_route("/{draft_id}/qr.{fmt}", warehouse_qr_file, methods=["GET"])
