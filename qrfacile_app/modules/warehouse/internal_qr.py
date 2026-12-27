"""QRFacile warehouse · internal qr. """
from fastapi import HTTPException, Request
from fastapi.responses import RedirectResponse, Response
from psycopg.rows import dict_row

from qrfacile_app.db import pg
from qrfacile_app.modules.drafts import valid_module_slug
from qrfacile_app.modules.publication import publish_draft
from qrfacile_app.modules.warehouse.app_ui import DRAFTS, EDITOR, ITEM, ROOT


async def prepare_internal_qr(request: Request, draft_id: int) -> RedirectResponse:
    return await publish_draft(request, draft_id, editor=EDITOR, incomplete="Completa la scheda prima di preparare il QR.")


def _unavailable() -> HTTPException:
    return HTTPException(404, "Scheda non disponibile", headers={"Cache-Control": "no-store"})


def open_internal_qr(request: Request, slug: str) -> Response:
    # Reuse the signed-in area gate; the code itself never grants access.
    try:
        user = EDITOR.owner(request)
    except HTTPException as exc:
        exc.headers = {**(exc.headers or {}), "Cache-Control": "no-store"}
        raise
    if not valid_module_slug(slug):
        raise _unavailable()
    with pg() as conn, conn.cursor(row_factory=dict_row) as cur:
        row = DRAFTS.get_published_by_slug(cur, int(user["id"]), slug)
    if not row or row.get("status") != "attiva":
        raise _unavailable()
    content = DRAFTS.content(row)
    if not ITEM.is_complete(content):
        raise _unavailable()
    from qrfacile_app.ai_bindings import decorate
    return decorate(ITEM.internal_response(content, return_href=ROOT, item_id=row.get("id")),"warehouse",slug)
