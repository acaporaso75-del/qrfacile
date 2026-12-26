"""Use the existing PNG, SVG and A4 generators for module QR downloads."""
from __future__ import annotations

from typing import TYPE_CHECKING
from urllib.parse import urlsplit

from fastapi import HTTPException, Request
from fastapi.responses import Response
from psycopg.rows import dict_row

from qrfacile_app.db import pg
from qrfacile_app.modules.drafts import valid_module_slug

if TYPE_CHECKING:
    from qrfacile_app.modules.private_editor import PrivateEditor

QR_FORMATS = frozenset({"png", "svg", "pdf"})


def module_qr_url(request: Request, prefix: str, slug: str, *, legacy_host_fallback: bool = False) -> str:
    base = str(getattr(request.app.state, "app_base_url", "") or "").rstrip("/")
    if legacy_host_fallback:
        # Preserve the existing Link URLs, including older runtime configurations.
        if not base:
            base = f"{request.url.scheme}://{request.headers.get('host', 'localhost:8000')}"
    else:
        unavailable = "L'indirizzo pubblico del QR non è configurato."
        try:
            origin = urlsplit(base)
            port = origin.port
        except ValueError as exc:
            raise HTTPException(503, unavailable) from exc
        if (origin.scheme not in ("http", "https") or not origin.hostname or port == 0
                or origin.username is not None or origin.path or "?" in base or "#" in base
                or any(char.isspace() for char in base)):
            raise HTTPException(503, unavailable)
    return f"{base}/{prefix}/{slug}"


def qr_download(url: str, module: str, slug: str, fmt: str) -> Response:
    from qrfacile_app import export_qr_ui

    if fmt == "png":
        data, media = export_qr_ui._qr_png(url, 30, 600), "image/png"
    elif fmt == "svg":
        data, media = export_qr_ui._qr_svg(url), "image/svg+xml"
    elif fmt == "pdf":
        data, media = export_qr_ui._qr_pdf_a4(url, 30, 600), "application/pdf"
    else:
        raise HTTPException(404, "Formato non disponibile")
    return Response(data, media_type=media, headers={
        "Content-Disposition": f'attachment; filename="qrfacile-{module}-{slug}.{fmt}"',
        "Cache-Control": "no-store",
    })


def published_qr_download(
    request: Request, draft_id: int, fmt: str, *, editor: PrivateEditor, unavailable: str,
) -> Response:
    """Only print a complete, published QR in the signed-in owner's module."""
    user = editor.owner(request)
    if fmt not in QR_FORMATS:
        raise HTTPException(404, "Formato non disponibile")
    drafts = editor.drafts
    with pg() as conn, conn.cursor(row_factory=dict_row) as cur:
        row = drafts.get_published(cur, int(user["id"]), draft_id)
    if not row or row.get("status") != "attiva" or not editor.content.is_complete(drafts.content(row)):
        raise HTTPException(404, unavailable)
    slug = row.get("slug")
    if not valid_module_slug(slug):
        raise HTTPException(404, unavailable)
    url = module_qr_url(request, drafts.prefix, slug)
    return qr_download(url, drafts.module, slug, fmt)
