"""Public resolver of module QR codes: GET /d/<slug> (QRFacile Link).

A printed QR must always open its content: this route works whether or not
the ``link`` module switch is on, and before the vertical-modules migration
(rows with only ``payload.url``). Statistics are written in their own short
transaction; any failure there never blocks the response.
"""
from __future__ import annotations

import logging
from collections.abc import Mapping
from datetime import datetime, timezone

from fastapi import APIRouter, Request
from pathlib import Path

from fastapi.responses import FileResponse, HTMLResponse, Response
from psycopg.rows import dict_row

from qrfacile_app.db import pg
from qrfacile_app.modules.content_types import CONTENT_TYPES, ContentType
from qrfacile_app.modules.stats import record_scan
from qrfacile_app.modules.switches import is_enabled  # noqa: F401 - re-exported for callers/tests
from qrfacile_app.services.storage import get_uploads_dir
from qrfacile_app.ui_shell import esc

router = APIRouter()
log = logging.getLogger(__name__)

# to_jsonb keeps the query valid before the module columns exist.
_LOOKUP = """
SELECT q.id, q.status, q.payload, q.qr_type,
       to_jsonb(q)->>'module' AS module,
       to_jsonb(q)->>'stats_level' AS stats_level
FROM qr_items q
WHERE q.slug=%s
"""
_LINK_LOOKUP = _LOOKUP + """
AND (
    to_jsonb(q)->>'module'='link'
    OR (q.qr_type='external' AND NULLIF(to_jsonb(q)->>'module', '') IS NULL)
)
LIMIT 1
"""
# One round trip for enrolled redirects. Legacy URLs still check live denials.
_SHIELD_LOOKUP = """
SELECT q.id,q.status,q.payload,q.qr_type,q.module,q.stats_level,v.digest AS approved,v.host_digest,
       v.valid_until>now() AS valid,
       EXISTS (SELECT 1 FROM shield_rules r WHERE r.tenant IN (0,q.owner_user_id)
         AND r.digest IN (v.digest,v.host_digest) AND r.decision='BLOCKED' AND r.expires>now()) AS blocked
FROM qr_items q LEFT JOIN LATERAL
    (SELECT digest,host_digest,valid_until FROM shield_versions
     WHERE qr=q.id AND tenant=q.owner_user_id ORDER BY id DESC LIMIT 1) v ON true
WHERE q.slug=%s AND (q.module='link' OR (q.qr_type='external' AND NULLIF(q.module,'') IS NULL))
LIMIT 1
"""
_TYPED_LOOKUP = _LOOKUP + """
AND to_jsonb(q)->>'module'=%s AND q.qr_type=%s
LIMIT 1
"""


def not_found(slug: str = "") -> HTMLResponse:
    report = f"<p><a href='/segnala/{esc(slug)}'>Segnala contenuto</a></p>" if slug else ""
    html = (
        "<!doctype html><html lang='it'><head><meta charset='utf-8'>"
        "<meta name='viewport' content='width=device-width,initial-scale=1'><title>QR non attivo</title>"
        "<link rel='stylesheet' href='/static/app.css'></head><body>"
        "<main style='max-width:640px;margin:60px auto;padding:24px'>"
        "<div class='card'><h1 class='h1'>QR non attivo</h1>"
        "<p>Questo QR non è collegato a nessun contenuto.</p>"
        f"{report}</div></main></body></html>"
    )
    return HTMLResponse(html, status_code=404, headers={"Cache-Control": "no-store"})


def _content(
    payload: dict, *, content_types: Mapping[str, ContentType] = CONTENT_TYPES,
) -> tuple[str, dict] | None:
    kind = payload.get("type") or "link"
    if not isinstance(kind, str) or kind not in content_types:
        return None
    contents = payload.get("content")
    content = contents.get(kind) if isinstance(contents, dict) else None
    if kind == "link" and not content:
        content = {"url": payload.get("url") or ""}
    if not isinstance(content, dict):
        return None
    if not content_types[kind].is_complete(content):
        return None
    return kind, content


# Our own monitoring (scripts/check_historic_qr.py) must not inflate statistics.
_INTERNAL_PROBES = ("qrfacile-historic-qr-check",)


def _record(request: Request, qr_item_id: int, level: str) -> None:
    if level not in ("counts", "detailed"):
        return
    if request.headers.get("user-agent", "") in _INTERNAL_PROBES:
        return
    try:
        with pg() as conn:
            with conn.cursor() as cur:
                # A slow statistics write must never hold up the scan.
                cur.execute("SET LOCAL statement_timeout = '300ms'")
                record_scan(
                    cur,
                    qr_item_id=qr_item_id,
                    level=level,
                    user_agent=request.headers.get("user-agent", ""),
                    accept_language=request.headers.get("accept-language", ""),
                    now=datetime.now(timezone.utc),
                )
            conn.commit()
    except Exception:  # noqa: BLE001 - statistics must never block a scan
        log.warning("module scan statistics not recorded", exc_info=True)


def _active_row(slug: str, module: str) -> dict | None:
    slug = (slug or "").strip()
    if not slug or len(slug) > 64 or "\x00" in slug:
        return None
    legacy_link = module == "link"
    with pg() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            if legacy_link:
                from ..shield.urls import allowed, mode, digest, normalize
                enforce = mode() == "ENFORCE"
                cur.execute(_SHIELD_LOOKUP if enforce else _LINK_LOOKUP, (slug,))
            else:
                cur.execute(_TYPED_LOOKUP, (slug, module, module))
            row = cur.fetchone()
            if legacy_link and row and enforce:
                data = row.get("payload")
                resolved = _content(data) if isinstance(data, dict) else None
                if resolved and resolved[0] in ("link", "review"):
                    target = normalize(resolved[1].get("url"))
                    if not target or row["blocked"]:
                        return None
                    if row["approved"] is None or not row["host_digest"]:
                        if not allowed(cur, row["id"], target):
                            return None
                    elif not row["valid"] or row["approved"] != digest(target):
                        return None
    if not row or str(row.get("status") or "").lower() != "attiva":
        return None
    assigned = row.get("module")
    qr_type = row.get("qr_type")
    if legacy_link:
        if assigned != "link" and not (assigned in (None, "") and qr_type == "external"):
            return None
    elif assigned != module or qr_type != module:
        return None
    return row


def published_module_content(
    slug: str, *, module: str, content_types: Mapping[str, ContentType],
) -> tuple[dict, str, dict] | None:
    """Resolve the same published content for a read or a stateless response."""
    row = _active_row(slug, module)
    if not row:
        return None
    payload = row.get("payload") if isinstance(row.get("payload"), dict) else {}
    resolved = _content(payload, content_types=content_types)
    if resolved is None:
        return None
    kind, content = resolved
    return row, kind, content


def module_logo(request: Request, slug: str, *, module: str = "link") -> Response:
    """Serve the logo only while the published QR shows a mini-page."""
    row = _active_row(slug, module)
    if not row:
        return not_found()
    payload = row.get("payload")
    if not isinstance(payload, dict) or payload.get("type") != "minipage":
        return not_found()
    if not isinstance(payload.get("content"), dict):
        return not_found()
    resolved = _content(payload)
    if resolved is None:
        return not_found()
    _, content = resolved
    logo = str(content.get("logo") or "")
    expected_prefix = f"modules/{module}/{int(row['id'])}/"
    if not logo.startswith(expected_prefix) or ".." in logo:
        return not_found()
    path = Path(get_uploads_dir()) / logo
    if not path.is_file():
        return not_found()
    return FileResponse(path, media_type="image/png", headers={
        "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff",
    })


def module_asset(request: Request, slug: str, name: str, *, module: str = "link") -> Response:
    """Files of an active QR (gallery photos, calendar file): never public under /uploads."""
    row = _active_row(slug, module)
    payload = (row or {}).get("payload") if isinstance((row or {}).get("payload"), dict) else {}
    resolved = _content(payload or {}) if row else None
    if resolved is None:
        return not_found()
    kind, content = resolved
    serve = getattr(CONTENT_TYPES[kind], "asset_response", None)
    response = serve(content, name) if serve else None
    return response if response is not None else not_found()


def resolve_module_qr(
    request: Request,
    slug: str,
    *,
    module: str = "link",
    content_types: Mapping[str, ContentType] | None = None,
) -> Response:
    slug = (slug or "").strip()
    if not slug or len(slug) > 64 or "\x00" in slug:
        return not_found()
    legacy_link = module == "link"
    if content_types is None:
        if not legacy_link:
            return not_found()
        content_types = CONTENT_TYPES
    report_slug = slug if legacy_link else ""
    resolved = published_module_content(slug, module=module, content_types=content_types)
    if resolved is None:
        return not_found(report_slug)
    row, kind, content = resolved
    try:
        response = content_types[kind].public_response(content, slug=slug)
    except Exception:  # noqa: BLE001 - e.g. a PDF file missing on disk
        log.warning("module content not servable", exc_info=True)
        return not_found(report_slug)
    if legacy_link:
        _record(request, int(row["id"]), row.get("stats_level") or "none")
    from qrfacile_app.ai_bindings import decorate
    return decorate(response,module,slug)


@router.get("/d/{slug}")
def link_public(request: Request, slug: str):
    return resolve_module_qr(request, slug, module="link")


@router.get("/d/{slug}/a/{name}")
def link_asset(request: Request, slug: str, name: str):
    return module_asset(request, slug, name, module="link")


@router.get("/d/{slug}/logo")
def link_logo(request: Request, slug: str):
    return module_logo(request, slug, module="link")
