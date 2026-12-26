"""Compose the shared stable-QR actions for local module acceptance."""
from collections.abc import Awaitable, Callable

from fastapi import APIRouter, Request
from fastapi.responses import RedirectResponse, Response

from qrfacile_app.csrf_core import csrf_input
from qrfacile_app.modules.private_editor import DetailActions, PrivateEditor
from qrfacile_app.ui_shell import esc


def public_qr_actions(*, root: str, prefix: str, title: str, publish: str, open_qr: str) -> DetailActions:
    def render(request: Request, draft_id: int, slug: str, published: bool) -> str:
        detail = esc(f"{root}/{draft_id}")
        if published:
            public = esc(f"/{prefix}/{slug}")
            actions = f"""
              <div class="row">
                <a class="btn btn-primary" href="{detail}/qr.pdf">Scarica PDF per la stampa</a>
                <a class="btn" href="{public}">{esc(open_qr)}</a>
                <a class="btn" href="{detail}/qr.png">Scarica QR PNG</a>
                <a class="btn" href="{detail}/qr.svg">Scarica QR SVG</a>
              </div>
            """
        else:
            actions = f"""
              <p class="p">Pubblica l'ultima versione salvata. Puoi controllarla in anteprima.</p>
              <form method="post" action="{detail}/publish">
                {csrf_input(request)}
                <button class="btn btn-primary" type="submit">{esc(publish)}</button>
              </form>
            """
        return f"""
          <section class="card" aria-labelledby="module-qr-title">
            <h2 class="h2" id="module-qr-title">{esc(title)}</h2>
            {actions}
          </section>
        """

    return render


def local_public_qr_router(
    editor: PrivateEditor, *, public: APIRouter,
    publish: Callable[[Request, int], Awaitable[RedirectResponse]],
    download: Callable[[Request, int, str], Response],
) -> APIRouter:
    async def publish_and_reopen(request: Request, draft_id: int) -> RedirectResponse:
        await publish(request, draft_id)
        return RedirectResponse(f"{editor.root}/{draft_id}", status_code=303)

    router = APIRouter()
    router.include_router(editor.router)
    router.add_api_route(f"{editor.root}/{{draft_id}}/publish", publish_and_reopen, methods=["POST"])
    router.add_api_route(f"{editor.root}/{{draft_id}}/qr.{{fmt}}", download, methods=["GET"])
    router.include_router(public)
    return router
