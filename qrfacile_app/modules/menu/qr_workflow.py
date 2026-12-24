"""QRFacile menu · qr workflow. """
from fastapi import APIRouter, Request
from fastapi.responses import RedirectResponse

from qrfacile_app.csrf_core import csrf_input
from qrfacile_app.modules.menu.app_ui import DRAFTS, ROOT, build_router
from qrfacile_app.modules.menu.export_ui import menu_qr_file
from qrfacile_app.modules.menu.public import resolve_menu_qr
from qrfacile_app.modules.menu.publication import publish_menu


def _actions(request: Request, draft_id: int, slug: str, published: bool) -> str:
    detail = f"{ROOT}/{draft_id}"
    if published:
        instructions = "Puoi aggiornare la carta senza ristampare il QR."
        actions = f"""
        <div class="row">
          <a class="btn btn-primary" href="{detail}/qr.pdf">Scarica PDF per la stampa</a>
          <a class="btn" href="/{DRAFTS.prefix}/{slug}">Apri il menù</a>
          <a class="btn" href="{detail}/qr.png">Scarica QR PNG</a>
          <a class="btn" href="{detail}/qr.svg">Scarica QR SVG</a>
        </div>
        """
    else:
        instructions = "Gli ospiti vedranno l'ultima versione salvata. Controllala nell'anteprima."
        actions = f"""
        <form method="post" action="{detail}/publish">
          {csrf_input(request)}
          <button class="btn btn-primary" type="submit">Pubblica il menù</button>
        </form>
        """
    return f"""
    <section class="card" aria-labelledby="menu-qr-title">
      <h2 class="h2" id="menu-qr-title">QR del menù</h2>
      <p class="p">{instructions}</p>
      {actions}
    </section>
    """


async def _publish_and_reopen(request: Request, draft_id: int) -> RedirectResponse:
    await publish_menu(request, draft_id)
    return RedirectResponse(f"{ROOT}/{draft_id}", status_code=303)


router = APIRouter()
router.include_router(build_router(detail_actions=_actions))
router.add_api_route(f"{ROOT}/{{draft_id}}/publish", _publish_and_reopen, methods=["POST"])
router.add_api_route(f"{ROOT}/{{draft_id}}/qr.{{fmt}}", menu_qr_file, methods=["GET"])
router.add_api_route(f"/{DRAFTS.prefix}/{{slug}}", resolve_menu_qr, methods=["GET"])
