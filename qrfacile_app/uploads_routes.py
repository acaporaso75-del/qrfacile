from urllib.parse import parse_qs

from fastapi import APIRouter, HTTPException, Path, Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool
from psycopg.rows import dict_row

from qrfacile_app.auth_core import require_any_role
from qrfacile_app.db import pg
from qrfacile_app.services.collaboration_access import require_label_permission
from qrfacile_app.services.storage import asset_absolute_path, normalize_asset_path

router = APIRouter()


def _cache_control(versioned: bool) -> str:
    return "public, max-age=31536000, immutable" if versioned else "public, max-age=3600, must-revalidate"


def _private_asset(request: Request, path: str) -> bool:
    """Check both the static mount and the fallback routes before opening a file."""
    try:
        relative = normalize_asset_path(path)
    except ValueError:
        raise HTTPException(404, "File non disponibile") from None
    parts = [part for part in relative.split("/") if part not in ("", ".")]
    if not parts or parts[0].lower() not in ("wine_assets", "labels"):
        return False
    if len(parts) != 4 or not parts[1].isascii() or not parts[1].isdigit() or len(parts[1]) > 18:
        raise HTTPException(404, "File non disponibile")
    roles = ("winery", "studio", "admin")
    try:
        if parts[0].lower() == "labels":
            if not parts[2].isascii() or not parts[2].isdigit() or len(parts[2]) > 18:
                raise HTTPException(404, "Etichetta non disponibile")
            user = require_any_role(request, roles)
            access = require_label_permission(user, int(parts[2]), "view")
            if access.winery_id != int(parts[1]):
                raise HTTPException(403, "Accesso negato")
            return True

        with pg() as conn, conn.cursor(row_factory=dict_row) as cur:
            cur.execute("""
                SELECT q.winery_id, i.status, a.img_thumb, a.img_optimized
                FROM qr_wines q
                LEFT JOIN qr_items i ON i.id=q.qr_item_id
                LEFT JOIN wine_assets a ON a.wine_id=q.id AND a.kind=%s
                WHERE q.id=%s
            """, (parts[2], int(parts[1])))
            row = cur.fetchone()
        if not row:
            raise HTTPException(404, "Vino non disponibile")
        if (row["status"] == "attiva" and parts[2] in ("front", "back")
                and relative in (row["img_thumb"], row["img_optimized"])):
            return False
        if row["winery_id"] is None:
            raise HTTPException(403, "Accesso negato")
        require_any_role(request, roles, winery_id=int(row["winery_id"]), need="view")
        return True
    except HTTPException as exc:
        if exc.status_code == 303:
            raise HTTPException(403, "Accesso negato") from None
        raise


class VersionedUploadStaticFiles(StaticFiles):
    async def get_response(self, path: str, scope):
        private = await run_in_threadpool(_private_asset, Request(scope), path)
        response = await super().get_response(path, scope)
        query = parse_qs(scope.get("query_string", b"").decode("latin-1"))
        response.headers["Cache-Control"] = "private, no-store" if private else _cache_control(bool(query.get("v")))
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response


def _serve_upload(path: str, *, versioned: bool = False):
    try:
        abs_path = asset_absolute_path(path)
    except ValueError:
        raise HTTPException(400, "Percorso file non valido")
    if not abs_path.is_file():
        raise HTTPException(404, "Immagine non disponibile")
    return FileResponse(str(abs_path), headers={"Cache-Control": _cache_control(versioned),"X-Content-Type-Options":"nosniff"})

@router.get("/uploads/{path:path}")
def uploads_get(request: Request, path: str = Path(...)):
    private = _private_asset(request, path)
    response = _serve_upload(path, versioned=bool(request.query_params.get("v")))
    if private:
        response.headers["Cache-Control"] = "private, no-store"
    return response

@router.head("/uploads/{path:path}")
def uploads_head(request: Request, path: str = Path(...)):
    return uploads_get(request, path)
