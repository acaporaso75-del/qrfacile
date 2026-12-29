import time
from typing import Iterable, Optional, Dict, Any
from urllib.parse import parse_qsl, quote, unquote, urlencode, urlsplit

from fastapi import Request, HTTPException
from psycopg.rows import dict_row
from starlette.routing import Match

from qrfacile_app.db import pg
from qrfacile_app.navigation_security import safe_local_path

COOKIE = "session_token"
SESSION_MAX_AGE_SECONDS = 60 * 60 * 24 * 14
# The server alone ends the session (see _session_user_id). The browser keeps the
# dead cookie a bit longer, only so that the login can say why it is asking again.
SESSION_COOKIE_MAX_AGE_SECONDS = SESSION_MAX_AGE_SECONDS + 60 * 60 * 24 * 30


def now() -> int:
    return int(time.time())


# ---------------------------------------------------------
# Redirect / error helpers
# ---------------------------------------------------------

def _opens_a_page(request: Request, path: str) -> bool:
    """True when this site answers a plain visit (GET) to the path."""
    scope = {"type": "http", "method": "GET", "path": unquote(path), "root_path": "", "headers": []}
    return any(route.matches(scope)[0] is Match.FULL for route in request.app.routes)


def _page_after_login(request: Request) -> str:
    """Page to open after the login; empty when the login should choose.

    A form is often sent to an address that accepts nothing else: opening it after
    the login would fail, so the user goes back to the page with the form. Only a
    path of this site is ever used.
    """
    path, query = request.url.path, request.url.query
    if getattr(request, "method", "GET") in ("GET", "HEAD"):
        return f"{path}?{query}" if query else path
    source = urlsplit(request.headers.get("referer") or "")
    if source.netloc.lower() == (request.headers.get("host") or "").lower() and _opens_a_page(request, source.path):
        # The messages of the previous visit are no longer true.
        kept = [(key, value) for key, value in parse_qsl(source.query) if key not in ("msg", "err")]
        page = safe_local_path(source.path + (f"?{urlencode(kept, safe='/')}" if kept else ""), fallback="")
        if page:
            return page
    return path if _opens_a_page(request, path) else ""


def _redirect_login(request: Optional[Request] = None) -> None:
    """
    Redirect pulito verso la login quando l'utente non è autenticato.
    Preserva in next la pagina da riaprire, così il login può riportarvi
    l'utente dopo l'accesso.
    """
    location = "/login?expired=1"
    if request is not None:
        try:
            next_url = _page_after_login(request)
            params = [f"next={quote(next_url, safe='/')}"] if next_url else []
            if request.cookies.get(COOKIE):
                # There was a session and it is no longer valid.
                params.append("expired=1")
            location = "/login" + (f"?{'&'.join(params)}" if params else "")
        except Exception:
            location = "/login?expired=1"

    raise HTTPException(
        status_code=303,
        detail="Accedi per continuare",
        headers={"Location": location},
    )


def _forbidden() -> None:
    raise HTTPException(status_code=403, detail="Accesso non autorizzato")


# ---------------------------------------------------------
# Session lookup
# Supporta sia sessions sia app_sessions
# ---------------------------------------------------------

def _session_user_id(token: str) -> Optional[int]:
    if not token:
        return None

    with pg() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            cutoff = now() - SESSION_MAX_AGE_SECONDS
            app_attempts = (
                ("SELECT user_id FROM app_sessions WHERE token=%s AND expires_at>now() LIMIT 1", (token,)),
                ("SELECT user_id FROM app_sessions WHERE token=%s AND expires_at>%s LIMIT 1", (token, now())),
                ("SELECT user_id FROM app_sessions WHERE token=%s AND created_at>=%s LIMIT 1", (token, cutoff)),
            )
            session_attempts = (
                ("SELECT user_id FROM sessions WHERE token=%s AND created_at>=%s LIMIT 1", (token, cutoff)),
                (
                    "SELECT user_id FROM sessions WHERE token=%s AND created_at>=now()-(%s * interval '1 second') LIMIT 1",
                    (token, SESSION_MAX_AGE_SECONDS),
                ),
            )
            for attempts in (app_attempts, session_attempts):
                for statement, params in attempts:
                    try:
                        cur.execute(statement, params)
                        r = cur.fetchone()
                        if r and r.get("user_id"):
                            return int(r["user_id"])
                        # The query shape is valid; try the fallback table, not weaker shapes.
                        break
                    except Exception:
                        # Compatibility attempts cover missing tables/columns and timestamp/epoch variants.
                        conn.rollback()

    return None


def _load_user(user_id: int) -> Optional[Dict[str, Any]]:
    with pg() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                """
                SELECT id, email, role, email_verified, email_verification_required
                FROM users
                WHERE id=%s
                LIMIT 1
                """,
                (int(user_id),),
            )
            return cur.fetchone()


# ---------------------------------------------------------
# Public API
# ---------------------------------------------------------

def get_current_user(request: Request) -> Dict[str, Any]:
    """
    Restituisce l'utente corrente: {id, email, role}.
    Se non è loggato, reindirizza alla login.
    Cache per-request in request.state.
    """
    cached = getattr(request.state, "_auth_user", None)
    if cached:
        return cached

    token = request.cookies.get(COOKIE) or ""
    uid = _session_user_id(token)

    if not uid:
        _redirect_login(request)

    u = _load_user(uid)

    if not u:
        _redirect_login(request)

    request.state._auth_user = u
    request.state._auth_token = token
    return u


def require_any_role(
    request: Request,
    roles: Iterable[str],
    *,
    winery_id: Optional[int] = None,
    need: str = "view",
) -> Dict[str, Any]:
    """
    Gate centrale di autenticazione/autorizzazione.

    roles:
      ruoli ammessi, esempio ("winery", "studio", "admin")

    winery_id:
      verifica il proprietario o il permesso delegato sulla cantina indicata

    need:
      "view" | "edit" | "create"

    Ritorna:
      dict utente

    Se non loggato:
      redirect a /login?expired=1

    Se non autorizzato:
      403
    """
    u = get_current_user(request)

    role = (u.get("role") or "").lower().strip()
    authorization_role = "studio" if role == "collaborator" else role
    roles_set = {r.lower().strip() for r in roles}

    if role != "admin" and bool(u.get("email_verification_required")) and not bool(u.get("email_verified")):
        raise HTTPException(
            status_code=303,
            detail="Verifica email richiesta",
            headers={"Location": "/verify-email-required"},
        )

    if authorization_role not in roles_set:
        _forbidden()

    # Admin sempre autorizzato
    if role == "admin":
        return u

    if authorization_role == "winery" and winery_id is not None:
        with pg() as conn, conn.cursor() as cur:
            cur.execute(
                "SELECT 1 FROM wineries WHERE id=%s AND owner_user_id=%s",
                (int(winery_id), int(u["id"])),
            )
            if cur.fetchone() is None:
                _forbidden()

    # Deleghe e ACL successive devono usare lo stesso ruolo effettivo.
    if authorization_role == "studio" and winery_id is not None:
        _require_studio_permission(
            studio_user_id=int(u["id"]),
            winery_id=int(winery_id),
            need=need,
        )

    return {**u, "role": authorization_role} if role == "collaborator" else u


# ---------------------------------------------------------
# Studio permissions
# ---------------------------------------------------------

def _require_studio_permission(studio_user_id: int, winery_id: int, need: str) -> None:
    need = (need or "view").lower().strip()

    if need not in ("view", "edit", "create"):
        need = "view"

    with pg() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                """
                SELECT can_view, can_edit, can_create
                FROM studio_clients
                WHERE studio_user_id=%s
                  AND winery_id=%s
                LIMIT 1
                """,
                (int(studio_user_id), int(winery_id)),
            )
            r = cur.fetchone()

    if not r:
        _forbidden()

    if need == "view" and not bool(r.get("can_view")):
        _forbidden()

    if need == "edit" and not bool(r.get("can_edit")):
        _forbidden()

    if need == "create" and not bool(r.get("can_create")):
        _forbidden()


def studio_allowed_wineries(studio_user_id: int, *, need: str = "view") -> list[int]:
    """
    Restituisce la lista degli winery_id accessibili dallo studio.

    need:
      view/edit/create filtra sulla colonna corrispondente.
    """
    need = (need or "view").lower().strip()

    col = "can_view"
    if need == "edit":
        col = "can_edit"
    elif need == "create":
        col = "can_create"

    with pg() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                f"""
                SELECT winery_id
                FROM studio_clients
                WHERE studio_user_id=%s
                  AND {col}=TRUE
                ORDER BY winery_id
                """,
                (int(studio_user_id),),
            )
            return [int(x["winery_id"]) for x in (cur.fetchall() or [])]


def winery_id_for_owner(user_id: int) -> Optional[int]:
    with pg() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                """
                SELECT id
                FROM wineries
                WHERE owner_user_id=%s
                LIMIT 1
                """,
                (int(user_id),),
            )
            r = cur.fetchone()

    return int(r["id"]) if r else None
