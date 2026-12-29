from fastapi import APIRouter, Request, Form, HTTPException
from fastapi.responses import RedirectResponse
from psycopg.rows import dict_row

from qrfacile_app.audit_core import write_audit_event
from qrfacile_app.auth_core import require_any_role, studio_allowed_wineries, winery_id_for_owner
from qrfacile_app.csrf_core import require_csrf
from qrfacile_app.db import pg
from qrfacile_app.g5_persona import ADMIN_CHOOSE
from qrfacile_app.navigation_security import safe_local_path

router = APIRouter()

COOKIE_NAME = "active_winery_id"


def _admin_allowed_wineries(cur) -> list[int]:
    cur.execute("SELECT id FROM wineries ORDER BY id")
    return [int(r["id"]) for r in (cur.fetchall() or [])]


def _allowed_wineries(user: dict) -> list[int]:
    role = (user.get("role") or "").lower().strip()

    with pg() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            if role == "admin":
                return _admin_allowed_wineries(cur)

    if role == "studio":
        return studio_allowed_wineries(int(user["id"]), need="view")

    wid = winery_id_for_owner(int(user["id"]))
    return [wid] if wid else []


def _save_admin_winery(request: Request, user: dict, winery_id: int | None) -> None:
    """Every page reads the admin's winery from users.admin_active_winery_id, never from the cookie.

    Role and winery are checked again by the statement that writes.
    """
    with pg() as conn, conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            """
            UPDATE users u SET admin_active_winery_id=%s
            FROM (SELECT id, admin_active_winery_id AS old_winery_id FROM users WHERE id=%s FOR UPDATE) previous
            WHERE u.id=previous.id AND lower(u.role)='admin'
              AND (%s::bigint IS NULL OR EXISTS (SELECT 1 FROM wineries WHERE id=%s))
            RETURNING previous.old_winery_id
            """,
            (winery_id, int(user["id"]), winery_id, winery_id),
        )
        saved = cur.fetchone()
        if not saved:
            raise HTTPException(403, f"Questa cantina non si può scegliere. {ADMIN_CHOOSE}")
        conn.commit()
    write_audit_event(
        action="admin_winery_context_set" if winery_id else "admin_winery_context_cleared",
        resource_type="winery", resource_id=winery_id, actor=user, request=request,
        metadata={"old_winery_id": saved["old_winery_id"], "new_winery_id": winery_id},
    )


def _is_admin(user: dict) -> bool:
    return (user.get("role") or "").lower().strip() == "admin"


@router.post("/app/set-winery")
def set_winery(
    request: Request, winery_id: int = Form(...), next_url: str = Form("/app/dashboard"), csrf_token: str = Form(""),
):
    require_csrf(request, csrf_token)
    user = require_any_role(request, ("winery", "studio", "admin"))
    allowed = _allowed_wineries(user)

    if int(winery_id) not in allowed:
        if _is_admin(user):
            raise HTTPException(403, f"Questa cantina non si può scegliere. {ADMIN_CHOOSE}")
        raise HTTPException(403, "Non puoi lavorare su questa cantina. Scegline un'altra o chiedi alla cantina di darti accesso.")
    if _is_admin(user):
        _save_admin_winery(request, user, int(winery_id))

    target = safe_local_path(next_url)

    resp = RedirectResponse(target, status_code=303)
    resp.set_cookie(
        COOKIE_NAME,
        str(int(winery_id)),
        httponly=True,
        samesite="lax",
        secure=(request.url.scheme == "https"),
        path="/",
    )
    return resp


@router.post("/app/clear-winery")
def clear_winery(request: Request, next_url: str = Form("/app/dashboard"), csrf_token: str = Form("")):
    require_csrf(request, csrf_token)
    user = require_any_role(request, ("winery", "studio", "admin"))
    if _is_admin(user):
        _save_admin_winery(request, user, None)

    target = safe_local_path(next_url)

    resp = RedirectResponse(target, status_code=303)
    resp.delete_cookie(COOKIE_NAME, path="/")
    return resp

