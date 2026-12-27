"""Publish a complete owner-scoped draft without replacing its QR."""
from fastapi import HTTPException, Request
from fastapi.responses import RedirectResponse
from psycopg.rows import dict_row

from qrfacile_app.csrf_core import CSRF_FIELD, require_csrf
from qrfacile_app.db import pg
from qrfacile_app.modules.drafts import valid_module_slug
from qrfacile_app.modules.private_editor import PrivateEditor


async def publish_draft(
    request: Request, draft_id: int, *, editor: PrivateEditor, incomplete: str,
) -> RedirectResponse:
    user = editor.owner(request)
    async with request.form(max_files=0, max_fields=2) as form:
        csrf = form.get(CSRF_FIELD)
        require_csrf(request, csrf if isinstance(csrf, str) else None)

    drafts = editor.drafts
    owner_id = int(user["id"])
    with pg() as conn, conn.cursor(row_factory=dict_row) as cur:
        row = drafts.get_for_publication(cur, owner_id, draft_id)
        if row is None or row.get("status") not in {"bozza", "attiva"}:
            raise HTTPException(404, "Bozza non trovata")
        if not editor.content.is_complete(drafts.content(row)):
            raise HTTPException(422, incomplete)
        slug = row.get("slug")
        if not valid_module_slug(slug):
            raise HTTPException(422, "L'indirizzo del QR della bozza non è disponibile.")
        if row["status"] == "bozza":
            from qrfacile_app.module_plans import allocate
            allocate(conn, owner_id, drafts.module, slug)
            if not drafts.mark_published(cur, owner_id, draft_id):
                raise HTTPException(409, "La bozza è cambiata. Riaprila e riprova.")
            conn.commit()
    return RedirectResponse(f"/{drafts.prefix}/{slug}", status_code=303)
