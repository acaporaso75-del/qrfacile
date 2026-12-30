# /opt/qrfacile/qrfacile_app/auth_routes.py
import asyncio
import base64
import ipaddress
import hmac
import json
import time
import secrets
import hashlib
import logging
import re
from types import SimpleNamespace
from urllib.parse import parse_qs, quote, urlencode, urlsplit

from fastapi import APIRouter, Depends, HTTPException, Request, Form
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from psycopg.rows import dict_row
from psycopg import sql
from passlib.hash import pbkdf2_sha256
from starlette.requests import ClientDisconnect

from qrfacile_app.db import pg
from qrfacile_app.auth_core import COOKIE, SESSION_COOKIE_MAX_AGE_SECONDS, get_current_user
from qrfacile_app.client_address import client_address
from qrfacile_app.csrf_core import _secret as csrf_secret, require_csrf_or_same_origin
from qrfacile_app.modules import switches
from qrfacile_app.navigation_security import safe_local_path
from qrfacile_app.password_policy import MAX_PASSWORD_LENGTH, MIN_PASSWORD_LENGTH, new_password_error
from qrfacile_app.services.transactional_email import send_text_email
from qrfacile_app.ui_shell import esc, logout_form, page, page_public, top_actions

router = APIRouter()
logger = logging.getLogger("qrfacile.auth_routes")

PASSWORD_RESET_TTL_SECONDS = 60 * 60
PASSWORD_RESET_WINDOW_SECONDS = 60 * 60
PASSWORD_RESET_MAX_REQUESTS = 5
PASSWORD_RESET_NEUTRAL_MSG = "Se l’email è registrata, riceverai un link per reimpostare la password."  # pragma: allowlist secret
LOGIN_FAILURE_WINDOW_SECONDS = 15 * 60
LOGIN_FAILURE_RETENTION_SECONDS = 24 * 60 * 60
LOGIN_PAIR_MAX_FAILURES = 10  # same account from the same address
LOGIN_IP_MAX_FAILURES = 50
LOGIN_IDENTITY_MAX_FAILURES = 100  # same account from any address
LOGIN_LIMITED_MSG = (
    "Email o password sbagliate, oppure troppi tentativi. "
    "Riprova tra 15 minuti oppure usa «Password dimenticata?»."
)
INVALID_LOGIN_HASH = "$pbkdf2-sha256$29000$lBLi/D.HsBYCIERIKaVUqg$Zy8JIhNq.YFMAYcld2I4LY0UhNxNTY2/KPs6E7XkZxs"  # pragma: allowlist secret



def now() -> int:
    return int(time.time())


def _create_session(user_id: int) -> str:
    token = secrets.token_urlsafe(32)
    with pg() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                "INSERT INTO sessions (token, user_id, created_at) VALUES (%s,%s,%s)",
                (token, int(user_id), now()),
            )
        conn.commit()
    return token


def _delete_session(token: str) -> None:
    if not token:
        return

    with pg() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            for index, table in enumerate(("app_sessions", "sessions")):
                savepoint = f"logout_session_{index}"
                cur.execute(sql.SQL("SAVEPOINT {}").format(sql.Identifier(savepoint)))
                try:
                    cur.execute(sql.SQL("DELETE FROM {} WHERE token=%s").format(sql.Identifier(table)), (token,))
                except Exception:
                    cur.execute(sql.SQL("ROLLBACK TO SAVEPOINT {}").format(sql.Identifier(savepoint)))
                finally:
                    cur.execute(sql.SQL("RELEASE SAVEPOINT {}").format(sql.Identifier(savepoint)))
        conn.commit()


def _revoke_user_sessions(cur, user_id: int) -> None:
    for index, table in enumerate(("app_sessions", "sessions")):
        savepoint = f"revoke_user_sessions_{index}"
        cur.execute(sql.SQL("SAVEPOINT {}").format(sql.Identifier(savepoint)))
        try:
            cur.execute(sql.SQL("DELETE FROM {} WHERE user_id=%s").format(sql.Identifier(table)), (int(user_id),))
        except Exception:
            cur.execute(sql.SQL("ROLLBACK TO SAVEPOINT {}").format(sql.Identifier(savepoint)))
        finally:
            cur.execute(sql.SQL("RELEASE SAVEPOINT {}").format(sql.Identifier(savepoint)))



def _clean_email(email: str) -> str:
    return "".join((email or "").split()).strip().lower()


def _login_identity_hash(email: str) -> str:
    return hashlib.sha256(_clean_email(email).encode("utf-8")).hexdigest()


def _login_client_ip(request: Request) -> str:
    """Address used to count failures; one IPv6 line (/64) counts as one address."""
    address = client_address(request) or ""
    try:
        if ipaddress.ip_address(address).version == 6:
            return str(ipaddress.ip_network(f"{address.split('%')[0]}/64", strict=False))
    except ValueError:
        pass
    return address


def _require_own_page(request: Request) -> None:
    """Refuse a login form sent by another site.

    Browsers always send Origin (or at least Referer) with a form from another site.
    Only the host is compared: behind a proxy the app may see http instead of https.
    """
    source = (request.headers.get("origin") or request.headers.get("referer") or "").strip()
    if not source:
        return
    try:
        host = urlsplit(source).netloc.lower()
    except ValueError:
        host = ""
    own = {(request.headers.get("host") or "").strip().lower(), urlsplit(_base_url(request)).netloc.lower()}
    if not host or host not in own:
        raise HTTPException(403, "Origine richiesta non autorizzata")


def _lock_login_rate_limit(cur, identity_hash: str, client_ip: str) -> None:
    # Serialize checks for the same identity/IP, otherwise concurrent attempts
    # could all observe the counter before any failure is recorded.
    lock_keys = {
        int.from_bytes(hashlib.sha256(value.encode("utf-8")).digest()[:8], "big", signed=True)
        for value in (identity_hash, client_ip)
        if value
    }
    for lock_key in sorted(lock_keys):
        cur.execute("SELECT pg_advisory_xact_lock(%s)", (lock_key,))


def _login_rate_limited(cur, identity_hash: str, client_ip: str, current_time: int) -> bool:
    _lock_login_rate_limit(cur, identity_hash, client_ip)
    cur.execute(
        "DELETE FROM login_failures WHERE created_at < %s",
        (current_time - LOGIN_FAILURE_RETENTION_SECONDS,),
    )
    window_start = current_time - LOGIN_FAILURE_WINDOW_SECONDS
    cur.execute(
        """
        SELECT
          COUNT(*) FILTER (WHERE identity_hash=%s AND client_ip=%s) AS pair_failures,
          COUNT(*) FILTER (WHERE identity_hash=%s) AS identity_failures,
          COUNT(*) FILTER (WHERE client_ip=%s AND client_ip<>'') AS ip_failures
        FROM login_failures
        WHERE created_at >= %s
        """,
        (identity_hash, client_ip, identity_hash, client_ip, window_start),
    )
    counts = cur.fetchone() or {}
    return (
        int(counts.get("pair_failures") or 0) >= LOGIN_PAIR_MAX_FAILURES
        or int(counts.get("identity_failures") or 0) >= LOGIN_IDENTITY_MAX_FAILURES
        or int(counts.get("ip_failures") or 0) >= LOGIN_IP_MAX_FAILURES
    )


def _base_url(request: Request) -> str:
    base = ""
    try:
        base = (getattr(request.app.state, "app_base_url", "") or "").rstrip("/")
    except Exception:
        base = ""

    if not base:
        host = request.headers.get("host", "")
        scheme = request.url.scheme
        if host:
            base = f"{scheme}://{host}".rstrip("/")

    return base


REGISTER_FORM_COOKIE = "register_form"
REGISTER_FORM_MAX_AGE_SECONDS = 10 * 60
# Proxies commonly allow 4 KB for all the response headers together.
REGISTER_FORM_MAX_BYTES = 1200  # JSON; about 1.8 KB as a signed Set-Cookie header
REGISTER_VALUE_MAX_LENGTH = 254
REGISTER_INVITE_MAX_LENGTH = 200
REGISTER_NEXT_MAX_LENGTH = 400
EMAIL_TAKEN = "Email già registrata."
ACCOUNT_NOT_CREATED = "Non siamo riusciti a creare l’account. Riprova tra poco."


class EmailTaken(Exception):
    """Raised out of the connection block, so psycopg itself closes the transaction."""


def _register_form_signature(path: str, content: str) -> str:
    # SHA-512 on purpose: csrf_token_for_request() publishes the SHA-256 HMAC of
    # any session cookie value, so a SHA-256 signature could be obtained from it.
    message = f"{REGISTER_FORM_COOKIE}|{path}|{content}".encode("utf-8", "surrogatepass")
    return hmac.new(csrf_secret(), message, hashlib.sha512).hexdigest()[:64]


def _read_register_form(raw: str, path: str) -> dict:
    """Content signed by this site for this page and still fresh, otherwise empty."""
    content, _, signature = raw.rpartition(".")
    expected = _register_form_signature(path, content)
    if not hmac.compare_digest(signature.encode("utf-8", "surrogatepass"), expected.encode()):
        return {}
    payload, _, issued = content.rpartition(".")
    if not 0 <= now() - int(issued) <= REGISTER_FORM_MAX_AGE_SECONDS:
        return {}
    return json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))


def _sent_by_another_site(request: Request) -> bool:
    """True only when the browser says so: some send neither Origin nor Referer."""
    own = {f"{request.url.scheme}://{request.headers.get('host', '')}".lower(), _base_url(request).lower()}
    origin = (request.headers.get("origin") or "").strip().rstrip("/").lower()
    if origin:
        return origin not in own
    referer = (request.headers.get("referer") or "").strip()
    if not referer:
        return False
    try:
        parts = urlsplit(referer)
    except ValueError:
        return True
    return f"{parts.scheme}://{parts.netloc}".lower() not in own


def _kept_values(values: dict) -> dict[str, str]:
    """Whole values only, in form order, until the size limit is reached."""
    kept: dict[str, str] = {}
    for key, value in values.items():
        value = value.strip() if isinstance(value, str) else ""
        if not value or len(value) > REGISTER_VALUE_MAX_LENGTH:
            continue
        candidate = json.dumps({**kept, key: value}, ensure_ascii=False)
        if len(candidate.encode("utf-8", "surrogatepass")) <= REGISTER_FORM_MAX_BYTES:
            kept[key] = value
    return kept


def inline_registration(request: Request) -> bool:
    return getattr(request, "headers", {}).get("X-QRFacile-Registration") == "inline"


def registration_feedback(message: str, field: str, *, updated=False) -> JSONResponse:
    # Only server-defined messages and field names, never request values.
    return JSONResponse(
        {"message": message, "field": field, "updated": updated,
         "existing": message.rstrip(".") == EMAIL_TAKEN.rstrip(".")},
        status_code=422, headers={"Cache-Control": "no-store"},
    )


def registration_success(request: Request, location: str) -> RedirectResponse | JSONResponse:
    if inline_registration(request):
        return JSONResponse({"login": location}, headers={"Cache-Control": "no-store"})
    return RedirectResponse(location, status_code=303)


def registration_error(
    request: Request, path: str, err: str, *, values: dict, field: str = "", invite: str = "", next: str = "",
    updated: bool = False,
) -> RedirectResponse | JSONResponse:
    """Back to the sign-up form keeping what was typed, never the password.

    Personal data must not end up in the URL (access logs, history): it travels
    in a short-lived signed HttpOnly cookie that the form page reads once and
    deletes. It stays limited to the form path, which rules out the __Host-
    prefix: that would send personal data along with every other request.
    Callers pass in ``values`` only the fields that may be shown again.
    """
    if inline_registration(request):
        response = registration_feedback(err, field, updated=updated)
        if not updated:
            return response
        # A document change needs a fresh GET. Carry the same allowlisted
        # fields as the non-JS flow without submitting credentials again.
    else:
        target = safe_local_path(next, fallback="")
        query = {
            "err": err,
            "field": field,
            "invite": invite if len(quote(invite, safe="", errors="replace")) <= REGISTER_INVITE_MAX_LENGTH else "",
            "next": target if len(quote(target, safe="", errors="replace")) <= REGISTER_NEXT_MAX_LENGTH else "",
        }
        response = RedirectResponse(
            f"{path}?{urlencode({key: value for key, value in query.items() if value}, errors='replace')}", status_code=303
        )
    kept = {} if _sent_by_another_site(request) else _kept_values(values)
    if kept:
        encoded = json.dumps(kept, ensure_ascii=False).encode("utf-8", "replace")
        content = f"{base64.urlsafe_b64encode(encoded).decode().rstrip('=')}.{now()}"
        response.set_cookie(
            key=REGISTER_FORM_COOKIE,
            value=f"{content}.{_register_form_signature(path, content)}",
            httponly=True,
            max_age=REGISTER_FORM_MAX_AGE_SECONDS,
            samesite="lax",
            secure=(request.url.scheme == "https" or _base_url(request).lower().startswith("https://")),
            path=path,
        )
    return response


def registration_form(
    request: Request | None, path: str, fields: tuple[str, ...], *, err: str, field: str
) -> SimpleNamespace:
    """Values to show again (only the known fields) and the field to correct."""
    values: dict[str, str] = {}
    raw = (getattr(request, "cookies", None) or {}).get(REGISTER_FORM_COOKIE) or ""
    if raw:
        # Whatever is wrong with it, a cookie must never break the page.
        try:
            stored = _read_register_form(raw, path)
            values = {key: stored[key] for key in fields if isinstance(stored.get(key), str)}
            "".join(values.values()).encode("utf-8")
        except (ValueError, AttributeError, RecursionError):
            values = {}
    return SimpleNamespace(values=values, err=err, field=field if err else "", login_next="", had_cookie=bool(raw), private=False)


def registration_response(html: str, form: SimpleNamespace, path: str) -> HTMLResponse:
    response = HTMLResponse(html)
    if form.had_cookie or form.private:
        response.headers["Cache-Control"] = "no-store"
    if form.had_cookie:
        response.delete_cookie(REGISTER_FORM_COOKIE, path=path)
    return response


def field_error(form: SimpleNamespace | None, name: str) -> tuple[str, str]:
    """Attributes for the control and the message to print next to it."""
    if form is None or not form.field or form.field != name:
        return "", ""
    links = ""
    if form.err == EMAIL_TAKEN:
        login = "/login" + (f"?next={quote(form.login_next, safe='/')}" if form.login_next else "")
        style = "text-decoration:underline !important"
        links = (
            f' <a href="{esc(login)}" style="{style}">Accedi</a> oppure '
            f'<a href="/forgot-password" style="{style}">Password dimenticata?</a>'
        )
    return (
        f' aria-invalid="true" aria-describedby="{esc(name)}-error" autofocus',
        f'<p id="{esc(name)}-error" style="margin:6px 0 0;font-size:14px;font-weight:700;color:#b91c1c">{esc(form.err)}{links}</p>',
    )


def restored_note(form: SimpleNamespace) -> str:
    if not form.values:
        return ""
    return (
        '<div class="note" style="margin-top:16px">Abbiamo conservato i dati che hai scritto. '
        "Per sicurezza scrivi di nuovo la password e conferma le caselle.</div>"
    )


# Added by script, so the button never appears where it could not work. The
# fields go back to type=password on submit.
SHOW_HIDE_SCRIPT = """
<script>
document.querySelectorAll('form').forEach(form => {
  const fields = [...form.querySelectorAll('input[type="password"]')];
  if (!fields.length) return;
  const button = document.createElement('button');
  const show = visible => {
    fields.forEach(field => { field.type = visible ? 'text' : 'password'; });
    button.textContent = visible ? 'Nascondi password' : 'Mostra password';
  };
  button.type = 'button';
  button.className = 'btn';
  button.style.marginTop = '8px';
  button.setAttribute('aria-controls', fields.map(field => field.id).join(' '));
  button.addEventListener('click', () => show(fields[0].type === 'password'));
  form.addEventListener('submit', () => show(false));
  show(false);
  fields[0].insertAdjacentElement('afterend', button);
});
</script>
"""


def _token_hash(token: str) -> str:
    return hashlib.sha256((token or "").encode("utf-8")).hexdigest()


def _send_password_reset_email(*, to_email: str, reset_link: str) -> tuple[bool, str]:
    return send_text_email(
        to_email=to_email,
        subject="Recupero password QRFACILE",
        body=f"""Buongiorno,

abbiamo ricevuto una richiesta di reimpostazione password per il tuo account QRFACILE.

Per scegliere una nuova password apri questo link entro 60 minuti:

{reset_link}

Se non hai richiesto tu il recupero password, ignora questa email.

QRFACILE
""",
    )


def _reset_request_ip(request: Request) -> str:
    try:
        return (request.client.host or "")[:80]
    except Exception:
        return ""


def _load_reset_token(cur, token: str) -> dict | None:
    token = (token or "").strip()
    if not token:
        return None

    cur.execute(
        """
        SELECT
          prt.id,
          prt.user_id,
          prt.expires_at,
          prt.used_at,
          u.email
        FROM password_reset_tokens prt
        JOIN users u ON u.id = prt.user_id
        WHERE prt.token_hash=%s
        LIMIT 1
        """,
        (_token_hash(token),),
    )
    return cur.fetchone()


def _reset_token_error(row: dict | None) -> str:
    if not row:
        return "Link di recupero non valido. Richiedi un nuovo link."
    if row.get("used_at"):
        return "Link di recupero già usato. Richiedi un nuovo link."
    if int(row.get("expires_at") or 0) < now():
        return "Link di recupero scaduto. Richiedi un nuovo link."
    return ""


def _forgot_password_body(msg: str = "", err: str = "", login: str = "/login") -> str:
    notice = f'<div class="note" role="status" aria-live="polite" style="margin-top:16px">{esc(msg)}</div>' if msg else ""
    error = f'<div class="note note-err" role="alert" style="margin-top:16px">{esc(err)}</div>' if err else ""
    return f"""
    <section style="max-width:760px;margin:34px auto 0;padding:0 20px">
      <div class="card" style="padding:28px">
        <h1 class="h1">Recupero password</h1>
        <div class="p" style="margin-top:10px;line-height:1.6">
          Inserisci l'email del tuo account QRFACILE. Se l'account esiste, riceverai un link valido per 60 minuti.
        </div>
        {notice}
        {error}
        <form method="post" action="/forgot-password" style="margin-top:22px;display:grid;gap:14px">
          <div>
            <label for="forgot-email" style="display:block;margin-bottom:7px;font-weight:700;color:#334155">Email</label>
            <input class="input" id="forgot-email" name="email" type="email" required autocomplete="email" placeholder="nome@azienda.it"
              style="width:100%;font-size:16px;padding:15px 15px;border-radius:14px">
          </div>
          <button class="btn btn-primary" type="submit" style="width:100%;font-size:16px;padding:15px 18px;border-radius:16px">
            Invia link di recupero
          </button>
          <a class="btn" href="{esc(login)}" style="text-align:center;border-radius:16px">Torna all'accesso</a>
        </form>
      </div>
    </section>
    """


def _reset_password_body(token: str, err: str = "", login: str = "/login") -> str:
    error = f'<div class="note note-err" role="alert" style="margin-top:16px">{esc(err)}</div>' if err else ""
    return f"""
    <section style="max-width:760px;margin:34px auto 0;padding:0 20px">
      <div class="card" style="padding:28px">
        <h1 class="h1">Reimposta password</h1>
        <div class="p" style="margin-top:10px;line-height:1.6">
          Scegli una nuova password per il tuo account QRFACILE.
        </div>
        {error}
        <form method="post" action="/reset-password" style="margin-top:22px;display:grid;gap:14px">
          <input type="hidden" name="token" value="{esc(token)}">
          <div>
            <label for="reset-password" style="display:block;margin-bottom:7px;font-weight:700;color:#334155">Nuova password</label>
            <input class="input" id="reset-password" name="password" type="password" required minlength="{MIN_PASSWORD_LENGTH}" maxlength="{MAX_PASSWORD_LENGTH}" autocomplete="new-password"
              placeholder="Almeno {MIN_PASSWORD_LENGTH} caratteri" style="width:100%;font-size:16px;padding:15px 15px;border-radius:14px">
          </div>
          <div>
            <label for="reset-password-confirm" style="display:block;margin-bottom:7px;font-weight:700;color:#334155">Conferma password</label>
            <input class="input" id="reset-password-confirm" name="password_confirm" type="password" required minlength="{MIN_PASSWORD_LENGTH}" maxlength="{MAX_PASSWORD_LENGTH}" autocomplete="new-password"
              placeholder="Ripeti la password" style="width:100%;font-size:16px;padding:15px 15px;border-radius:14px">
          </div>
          <button class="btn btn-primary" type="submit" style="width:100%;font-size:16px;padding:15px 18px;border-radius:16px">
            Salva nuova password
          </button>
          <a class="btn" href="{esc(login)}" style="text-align:center;border-radius:16px">Torna all'accesso</a>
        </form>
      </div>
    </section>
    {SHOW_HIDE_SCRIPT}
    """


MODULE_HOMES = {"wine": "/app/dashboard", "link": "/app/link"}


def default_landing(role: str, last_module: str | None = None) -> str:
    """First page after login when no safe ``next`` was given.

    The module used last wins; on the very first access a new business
    account chooses on /app/start, while existing wineries keep landing on
    their wines.
    """
    if (last_module or "") in MODULE_HOMES:
        return MODULE_HOMES[last_module]
    role = (role or "").lower().strip()
    if role == "winery":
        return "/app/dashboard"
    return "/app/start"


def reachable_landing(role: str, path: str) -> str:
    """Chi usava QRFacile Link non arriva su una pagina che ora è spenta; l'admin la vede sempre."""
    home = MODULE_HOMES["link"]
    of_link = path.partition("?")[0] == home or path.startswith(home + "/")
    if of_link and (role or "").lower().strip() != "admin" and not switches.is_enabled("link"):
        return default_landing(role)
    return path


def _asked_page(next: str) -> str:
    """La pagina chiesta, se è di questo sito; altrimenti vuota."""
    # Sicurezza: accetta solo percorsi interni, niente redirect esterni.
    next_url = safe_local_path(next, fallback="")
    if urlsplit(next_url).path.rstrip("/") == "/login":
        return ""  # chi è entrato tornerebbe subito qui
    return next_url


LOGIN_INTRO = "Gestisci i tuoi QR e le pagine che aprono, in modo semplice, ordinato e aggiornabile."
_LOGIN_INTROS = {
    "wine": "Gestisci etichette digitali vino, QR code, lotti, crediti ed esportazioni in modo semplice, ordinato e aggiornabile.",
    "link": "Gestisci i tuoi QR Link e cambia la pagina che aprono senza ristamparli.",
    "vcard": "Gestisci i biglietti da visita digitali e i loro QR, e scarica i file per la stampa.",
    "marketing": "Gestisci campagne e pagine promozionali con i loro QR.",
    "menu": "Gestisci il tuo menù digitale: aggiorna piatti e prezzi senza ristampare il QR.",
    "events": "Gestisci i programmi dei tuoi eventi e aggiorna orari e sale senza ristampare il QR.",
    "quiz": "Gestisci quiz e formazione con i loro QR.",
    "warehouse": "Gestisci gli articoli del magazzino e le loro ubicazioni con QR privati.",
}
# Le pagine che appartengono a un modulo; quelle comuni a tutti (crediti, inviti, scelta del modulo) restano fuori.
_MODULE_PAGES = {
    **{f"/app/{name}": "wine" for name in (
        "dashboard", "new-wine", "new-wine-master", "new-label", "wine", "label", "labels", "wine-formats", "modules/wine", "export",
        "compliance-replays")},
    "/preview": "wine", "/app/business-cards": "vcard",
    **{f"/app/{key}": key for key in ("link", "marketing", "menu", "events", "quiz", "warehouse")},
    **{f"/app/ai/{key}": key for key in _LOGIN_INTROS},
}
_ALWAYS_OPEN_LINK_PAGES = ("/app/new-external/", "/app/external/")  # si aprono anche con QR Link spento


def _module_on(module: str) -> bool:
    """Vero se il modulo è acceso; se non si riesce a saperlo vale come spento, perché «Accedi» deve aprirsi sempre."""
    try:
        if module == "wine":
            return True  # non ha un interruttore
        if module == "vcard":
            from qrfacile_app import business_card_ui

            return business_card_ui.enabled()
        if module == "marketing":
            from qrfacile_app import marketing_beta

            return marketing_beta.enabled()
        # La pagina ha già letto un interruttore: se il database non ha risposto non si aspetta una seconda volta.
        return not switches.would_wait(module) and switches.is_enabled(module)
    except Exception:
        logger.warning("login_intro_switch_unreadable module=%s", module)
        return False


def login_intro(next: str) -> str:
    """La frase iniziale di «Accedi» per il modulo acceso della pagina chiesta: sempre un testo scritto qui, mai l'indirizzo."""
    path = urlsplit(_asked_page(next)).path.rstrip("/") + "/"
    if path.startswith(_ALWAYS_OPEN_LINK_PAGES):
        return _LOGIN_INTROS["link"]
    for page_path, module in _MODULE_PAGES.items():
        if path.startswith(page_path + "/"):
            return _LOGIN_INTROS[module] if _module_on(module) else LOGIN_INTRO
    return LOGIN_INTRO


INVITE_RESUME = "/app/invite/resume"
# Il riferimento lasciato dal link ricevuto, oppure il link stesso, anche se un programma di posta vi ha aggiunto qualcosa in coda.
_INVITE_PAGE = re.compile(r"/app/invite/(?:resume|(?P<kind>studio|winery|collaborator|label|wine)/accept/(?P<token>[A-Za-z0-9_-]+)/?(?:[?#].*)?)")


def asked_invite(request: Request | None, next: str) -> SimpleNamespace | None:
    """L'invito a cui si vuole tornare, None se la pagina chiesta è un'altra.

    ``account``: «studio» o «winery», il solo tipo di account che può rispondere; vuoto se non si sa.
    ``resume``: vero se questo browser ha già aperto l'invito e lo ritrova senza il codice del link.
    ``link``: la pagina dell'invito, se il suo indirizzo è già in quello chiesto; altrimenti vuoto.
    """
    asked = _INVITE_PAGE.fullmatch(safe_local_path(next, fallback=""))
    if not asked:
        return None
    from qrfacile_app.invitations_ui import opened_invite_type  # quel modulo importa questo

    opened = opened_invite_type(request, asked["token"] or "") if request else ""
    kind = opened or asked["kind"] or ""  # il tipo scritto nel link lo conosce già chi lo ha
    link = f"/app/invite/{asked['kind']}/accept/{asked['token']}" if asked["token"] else ""
    return SimpleNamespace(account="" if not kind else "winery" if kind == "winery" else "studio", resume=bool(opened), link=link)


def invite_link_left(request: Request) -> str:
    """Il link dell'invito, se si arriva proprio dalla sua pagina su questo sito; altrimenti vuoto."""
    try:
        source = urlsplit(request.headers.get("referer") or "")
    except ValueError:
        return ""
    own = {(request.headers.get("host") or "").strip().lower(), urlsplit(_base_url(request)).netloc.lower()}
    invite = asked_invite(None, source.path) if source.netloc and source.netloc.lower() in own else None
    return invite.link if invite else ""


def login_after_registration(request: Request, next: str) -> RedirectResponse | JSONResponse:
    """L'accesso dopo la registrazione, che poi porta alla pagina chiesta.

    Se è un invito ancora in attesa lo ricorda questo browser, come quando si apre il link: il codice non resta
    nell'indirizzo. Un invito che non si può ricordare tiene il suo link, e la sua pagina spiega il perché.
    Se questo browser lo ricordava già, i 30 minuti ripartono da adesso: la registrazione può averne usati molti.
    """
    from qrfacile_app.invitations_ui import keep_opened_invite, remember_invite, waiting_invite_value  # quel modulo importa questo

    target = safe_local_path(next, fallback="")
    invite = asked_invite(request, target)
    reference = waiting_invite_value(invite.link) if invite and not invite.resume and invite.link else ""
    if invite and (invite.resume or reference):
        target = INVITE_RESUME
    response = registration_success(request, "/login?created=1" + (f"&next={quote(target, safe='/')}" if target else ""))
    if reference:
        remember_invite(request, response, reference)
    elif invite and invite.resume:
        keep_opened_invite(request, response)
    return response


def _login_path(request: Request | None) -> str:
    """La pagina di accesso; se questo browser ha aperto un invito ancora in attesa, dopo l'accesso lo ritrova."""
    invite = asked_invite(request, INVITE_RESUME)
    return f"/login?next={INVITE_RESUME}" if invite and invite.resume else "/login"


def page_after_login(u: dict, next: str = "") -> str:
    """Pagina per chi è entrato: quella chiesta, se è di questo sito, altrimenti la sua area."""
    next_url = _asked_page(next)
    if not next_url:
        # Wineries go straight to their wines; the module chooser is for
        # studios and admins (and stays reachable from the "Menu" link).
        next_url = default_landing(u.get("role") or "", u.get("last_module"))
    next_url = reachable_landing(u.get("role") or "", next_url)

    if (
        (u.get("role") or "").lower().strip() != "admin"
        and bool(u.get("email_verification_required"))
        and not bool(u.get("email_verified"))
    ):
        next_url = f"/verify-email-required?next={quote(next_url, safe='/')}"
    return next_url


def signed_in_user(request: Request) -> dict | None:
    """Chi ha una sessione valida, altrimenti None: le pagine pubbliche si aprono comunque.

    Usa lo stesso controllo delle pagine riservate, così /login non rimanda mai
    a una pagina che rimanderebbe a /login.
    """
    if not request.cookies.get(COOKIE):
        return None
    try:
        user = get_current_user(request)
        with pg() as conn:
            with conn.cursor(row_factory=dict_row) as cur:
                cur.execute(
                    "SELECT to_jsonb(users)->>'last_module' AS last_module FROM users WHERE id=%s",
                    (int(user["id"]),),
                )
                row = cur.fetchone() or {}
    except HTTPException:
        return None
    except Exception as e:
        logger.warning("Session lookup on a public page failed: %s", type(e).__name__)
        return None
    return {**user, "last_module": row.get("last_module")}


_LOGIN_BUTTON = '<a class="btn" href="/login">Accedi</a>'
_LOGIN_BUTTON_PRIMARY = '<a class="btn btn-primary" href="/login">Accedi</a>'


def public_page_response(request: Request, html: str) -> HTMLResponse:
    """Una pagina pubblica; chi è già entrato trova la sua area al posto di «Accedi».

    La sua copia non va conservata da nessuna cache, e una cache condivisa deve
    distinguere le richieste con sessione da quelle dei visitatori.
    """
    headers = {"Vary": "Cookie"}
    user = signed_in_user(request)
    if user:
        area = esc(page_after_login(user))
        html = html.replace(_LOGIN_BUTTON, f'<a class="btn" href="{area}">La tua area</a>')
        html = html.replace(_LOGIN_BUTTON_PRIMARY, f'<a class="btn btn-primary" href="{area}">La tua area</a>')
        headers["Cache-Control"] = "private, no-store"
    return HTMLResponse(html, headers=headers)


@router.get("/forgot-password", response_class=HTMLResponse)
def forgot_password_get(request: Request, msg: str = "", err: str = ""):
    login = _login_path(request)
    actions = top_actions(
        ("/", "Home"),
        (login, "Accedi"),
        ("/support", "Supporto"),
    )
    response = HTMLResponse(page(
        title="QRFACILE · Recupero password",
        subtitle="Recupero password",
        body_html=_forgot_password_body(msg=msg, err=err, login=login),
        actions_html=actions,
        msg="",
        err="",
    ))
    if login != "/login":
        # L'invito si ritrova finché vale il link per la nuova password. Succede per ogni indirizzo scritto, registrato o no.
        from qrfacile_app.invitations_ui import keep_opened_invite  # quel modulo importa questo

        keep_opened_invite(request, response, max_age=PASSWORD_RESET_TTL_SECONDS)
    return response


@router.post("/forgot-password")
def forgot_password_post(request: Request, email: str = Form(...)):
    email = _clean_email(email)

    if email and "@" in email and "." in email:
        try:
            with pg() as conn:
                with conn.cursor(row_factory=dict_row) as cur:
                    cur.execute(
                        "SELECT id, email FROM users WHERE lower(email)=lower(%s) LIMIT 1 FOR UPDATE",
                        (email,),
                    )
                    u = cur.fetchone()

                    if u:
                        ts = now()
                        cur.execute(
                            """SELECT COUNT(*) AS request_count
                               FROM password_reset_tokens
                               WHERE user_id=%s AND created_at>=%s""",
                            (int(u["id"]), ts - PASSWORD_RESET_WINDOW_SECONDS),
                        )
                        request_count = int((cur.fetchone() or {}).get("request_count") or 0)
                        if request_count >= PASSWORD_RESET_MAX_REQUESTS:
                            conn.commit()
                            return forgot_password_get(request, msg=PASSWORD_RESET_NEUTRAL_MSG)

                        raw_token = secrets.token_urlsafe(32)
                        exp = ts + PASSWORD_RESET_TTL_SECONDS
                        request_ip = _reset_request_ip(request)
                        cur.execute(
                            """UPDATE password_reset_tokens SET used_at=%s
                               WHERE user_id=%s AND used_at IS NULL""",
                            (ts, int(u["id"])),
                        )
                        cur.execute(
                            """
                            INSERT INTO password_reset_tokens
                              (user_id, token_hash, created_at, expires_at, request_ip)
                            VALUES
                              (%s,%s,%s,%s,%s)
                            """,
                            (int(u["id"]), _token_hash(raw_token), ts, exp, request_ip or None),
                        )
                        conn.commit()

                        reset_link = f"{_base_url(request)}/reset-password?token={raw_token}"
                        sent, smtp_error = _send_password_reset_email(
                            to_email=u.get("email") or email,
                            reset_link=reset_link,
                        )
                        if not sent:
                            logger.warning(
                                "Password reset email not sent for user_id=%s: %s",
                                int(u["id"]),
                                (smtp_error or "")[:180],
                            )
                    else:
                        conn.commit()
        except Exception as e:
            logger.warning("Password reset request failed: %s", str(e)[:180])

    return forgot_password_get(request, msg=PASSWORD_RESET_NEUTRAL_MSG)


@router.get("/reset-password", response_class=HTMLResponse)
def reset_password_get(request: Request, token: str = ""):
    token = (token or "").strip()
    login = _login_path(request)
    actions = top_actions(
        ("/", "Home"),
        (login, "Accedi"),
        ("/forgot-password", "Richiedi nuovo link"),
    )

    row = None
    err = ""
    try:
        with pg() as conn:
            with conn.cursor(row_factory=dict_row) as cur:
                row = _load_reset_token(cur, token)
        err = _reset_token_error(row)
    except Exception as e:
        logger.warning("Password reset token validation failed: %s", str(e)[:180])
        err = "Link di recupero non valido. Richiedi un nuovo link."

    if err:
        body = f"""
        <section style="max-width:760px;margin:34px auto 0;padding:0 20px">
          <div class="card" style="padding:28px">
            <h1 class="h1" style="margin:0">Link non valido</h1>
            <div class="note note-err" role="alert" style="margin-top:16px">{esc(err)}</div>
            <div class="row" style="margin-top:18px;gap:10px;flex-wrap:wrap">
              <a class="btn btn-primary" href="/forgot-password">Richiedi nuovo link</a>
              <a class="btn" href="{esc(login)}">Torna all'accesso</a>
            </div>
          </div>
        </section>
        """
    else:
        body = _reset_password_body(token, login=login)

    return HTMLResponse(page(
        title="QRFACILE · Reimposta password",
        subtitle="Reimposta password",
        body_html=body,
        actions_html=actions,
        msg="",
        err="",
    ))


@router.post("/reset-password")
def reset_password_post(
    request: Request,
    token: str = Form(...),
    password: str = Form(...),
    password_confirm: str = Form(""),
):
    token = (token or "").strip()
    password = password or ""
    password_confirm = password_confirm or ""
    login = _login_path(request)

    policy_error = new_password_error(password)
    if policy_error:
        return HTMLResponse(page(
            title="QRFACILE · Reimposta password",
            subtitle="Reimposta password",
            body_html=_reset_password_body(token, err=policy_error, login=login),
            actions_html=top_actions((login, "Accedi"), ("/forgot-password", "Richiedi nuovo link")),
            msg="",
            err="",
        ))

    if password_confirm and password != password_confirm:
        return HTMLResponse(page(
            title="QRFACILE · Reimposta password",
            subtitle="Reimposta password",
            body_html=_reset_password_body(token, err="Le password non coincidono.", login=login),
            actions_html=top_actions((login, "Accedi"), ("/forgot-password", "Richiedi nuovo link")),
            msg="",
            err="",
        ))

    try:
        with pg() as conn:
            with conn.cursor(row_factory=dict_row) as cur:
                row = _load_reset_token(cur, token)
                err = _reset_token_error(row)
                if err:
                    conn.rollback()
                    return RedirectResponse("/forgot-password?err=Link%20non%20valido%20o%20scaduto", status_code=303)

                user_id = int(row["user_id"])
                pass_hash = pbkdf2_sha256.hash(password)
                ts = now()

                cur.execute(
                    "UPDATE users SET pass_hash=%s WHERE id=%s",
                    (pass_hash, user_id),
                )
                cur.execute(
                    """
                    UPDATE password_reset_tokens
                    SET used_at=%s
                    WHERE user_id=%s
                      AND used_at IS NULL
                    """,
                    (ts, user_id),
                )
                _revoke_user_sessions(cur, user_id)
                # The owner proved control of the mailbox: old errors no longer count.
                cur.execute("DELETE FROM login_failures WHERE identity_hash=%s", (_login_identity_hash(row["email"]),))
                conn.commit()
    except Exception as e:
        logger.warning("Password reset update failed: %s", str(e)[:180])
        return RedirectResponse("/forgot-password?err=Impossibile%20reimpostare%20la%20password", status_code=303)

    return RedirectResponse("/login?reset=1" + (f"&next={INVITE_RESUME}" if login != "/login" else ""), status_code=303)


@router.get("/login", response_class=HTMLResponse)
def login_get(request: Request, expired: str = "", created: str = "", reset: str = "", err: str = "", next: str = ""):
    # Dopo una registrazione o una nuova password il messaggio può riguardare un altro account: il modulo resta.
    user = None if created == "1" or reset == "1" else signed_in_user(request)
    left = invite_link_left(request) if next == INVITE_RESUME else ""
    if left and not asked_invite(request, next).resume:
        next = left  # la pagina dell'invito è rimasta aperta troppo a lungo: si torna al suo link
    if user:
        area = page_after_login(user, next)
        # La pagina chiesta e quella di verifica dell'email dicono già da sole dove si è e con quale account.
        if _asked_page(next) or area.startswith("/verify-email-required"):
            return RedirectResponse(area, status_code=303, headers={"Cache-Control": "private, no-store"})
        return _already_signed_in_page(str(user.get("email") or ""), area)
    return _login_page(expired=expired, created=created, reset=reset, err=err, next=next, request=request)


def _already_signed_in_page(email: str, area: str) -> HTMLResponse:
    """Chi apre /login con una sessione aperta sa quale account è, e può uscire per usarne un altro."""
    return HTMLResponse(page_public(
        title="QRFACILE · Sei già collegato",
        subtitle="Accesso",
        body_html=f"""
        <div class="card" style="max-width:560px;margin:0 auto">
          <h1 class="h1">Sei già collegato</h1>
          <div class="p" style="margin-top:10px;overflow-wrap:anywhere">Su questo dispositivo è aperto l’account <b>{esc(email)}</b>.
            Per usare un altro account, prima esci da questo.</div>
          <div class="row" style="margin-top:16px;gap:10px;flex-wrap:wrap">
            <a class="btn btn-primary" href="{esc(area)}">Vai alla tua area</a>
            {logout_form("Esci e accedi")}
          </div>
        </div>
        """,
        actions_html=top_actions(("/", "Home"), ("/support", "Assistenza")),
        robots="noindex,nofollow",
    ), headers={"Cache-Control": "private, no-store"})


def _login_page(*, expired: str = "", created: str = "", reset: str = "", err: str = "", next: str = "", request: Request | None = None) -> HTMLResponse:
    msg = ""

    expired_note = ""
    if expired == "1":
        expired_note = """
        <div class="note" role="status" style="max-width:1120px;margin:18px auto 0">
          <b>La sessione è scaduta. Accedi di nuovo.</b>
        </div>
        """
    elif created == "1":
        msg = ("Account creato. Ti abbiamo inviato un’email: apri il link per attivare "
               "l’account, poi accedi qui. Non la trovi? Controlla anche nella cartella Spam; "
               "dopo l’accesso potrai chiederne un’altra.")
    elif reset == "1":
        msg = "Password aggiornata. Ora puoi accedere."

    from qrfacile_app.modules.switches import is_enabled

    invite = asked_invite(request, next)
    # La registrazione aziendale esiste solo con il modulo Link acceso; un account aziendale non può rispondere agli inviti.
    companies = is_enabled("link") and not invite
    company_button = """<a class="btn" href="/register-business" style="
                  grid-column:1 / -1;
                  border-radius:999px;
                  text-align:center;
                  padding-left:14px;
                  padding-right:14px;
                ">
                  Registrati come Azienda o Professionista
                </a>""" if companies else ""
    # Con un invito si propone solo l'account che può rispondere; il codice del link non passa mai nelle registrazioni.
    wineries, studios = (not invite or invite.account != "studio"), (not invite or invite.account != "winery")
    winery_link = "/register-winery" + ("?next=/app/invite/resume" if invite and invite.resume else "")
    studio_link = "/register-studio" + ("?next=/app/invite/resume" if invite and invite.resume else "")
    account_note = "Cantina o studio grafico: etichette digitali vino."
    if companies:
        account_note += " Azienda o professionista: biglietti da visita, QR Link e altri moduli."
    if invite and invite.account:
        account_note = f"Per rispondere all’invito serve un account {'Cantina' if invite.account == 'winery' else 'Studio Grafico'}."
        if not invite.resume:
            account_note += " Prima di registrarti apri l’invito: così dopo lo ritrovi." if invite.link else " Dopo la registrazione riapri il link ricevuto."
    elif invite:
        account_note = ("Se ti ha invitato una cantina scegli Studio Grafico; se ti ha invitato uno studio scegli Cantina. "
                        "Dopo la registrazione riapri il link ricevuto.")
    # Il codice resta solo nel link dell'invito, che è già nell'indirizzo chiesto: non passa nelle registrazioni.
    invite_button = f'<a class="btn btn-primary" href="{esc(invite.link)}" style="margin-top:14px">Apri l’invito</a>' if invite and invite.link and not invite.resume else ""
    pill_style = "border-radius:999px;text-align:center;white-space:nowrap;padding-left:14px;padding-right:14px"
    winery_button = f'<a class="btn btn-primary" href="{esc(winery_link)}" style="{pill_style}">Registrati come Cantina</a>' if wineries else ""
    studio_button = f'<a class="btn" href="{esc(studio_link)}" style="{pill_style}">Registrati come Studio Grafico</a>' if studios else ""
    actions = top_actions(
        ("/", "Home"),
        ("/pricing", "Prezzi"),
        *([("/register-business", "Registrati come Azienda")] if companies else []),
        *([(winery_link, "Registrati come Cantina")] if wineries else []),
        *([(studio_link, "Registrati come Studio Grafico")] if studios else []),
    )

    body = """
    <section style="max-width:1120px;margin:34px auto 0;padding:0 28px">
      <div class="card" style="
        padding:0;
        overflow:hidden;
        border:1px solid rgba(2,8,23,.08);
        box-shadow:0 24px 80px rgba(2,8,23,.10);
        background:linear-gradient(135deg,rgba(255,255,255,.96),rgba(248,252,250,.92));
      ">
        <div class="login-grid" style="
          display:grid;
          grid-template-columns:1.1fr .9fr;
          gap:0;
          align-items:stretch;
        ">

          <div style="padding:42px 42px 38px">
            <div style="text-align:left">
              <h1 class="h1" style="margin:0;font-size:36px;letter-spacing:-.8px">
                Accedi a QRFACILE
              </h1>

              <div class="p" style="font-size:16px;margin-top:12px;line-height:1.6">
                """ + login_intro(next) + """
              </div>
            </div>

            <form method="post" action="/login" style="margin-top:28px">
              <input type="hidden" name="next" value="__LOGIN_RETURN_PATH__">
              <div style="display:grid;gap:14px">
                <div>
                  <label for="login-email" style="display:block;margin-bottom:7px;font-weight:700;color:#334155">
                    Email
                  </label>
                  <input class="input" id="login-email" name="email" type="email" required
                    placeholder="nome@azienda.it" autocomplete="email"
                    style="width:100%;font-size:16px;padding:15px 15px;border-radius:14px">
                </div>

                <div>
                  <label for="login-password" style="display:block;margin-bottom:7px;font-weight:700;color:#334155">
                    Password
                  </label>
                  <input class="input" id="login-password" name="password" type="password" required
                    placeholder="••••••••" autocomplete="current-password"
                    style="width:100%;font-size:16px;padding:15px 15px;border-radius:14px">
                  <div style="margin-top:8px;text-align:right">
                    <a href="/forgot-password" style="font-size:13px;font-weight:800;color:#0f766e;text-decoration:none">Password dimenticata?</a>
                  </div>
                </div>
              </div>

              <div style="margin-top:22px;display:grid;gap:11px">
                <button class="btn btn-primary" type="submit" style="
                  width:100%;
                  font-size:17px;
                  padding:16px 20px;
                  border-radius:16px;
                  font-weight:800;
                  box-shadow:0 14px 35px rgba(20,184,166,.20);
                ">
                  Entra
                </button>

                <a class="btn" href="/" style="
                  width:100%;
                  font-size:15px;
                  padding:14px 18px;
                  border-radius:16px;
                  text-align:center;
                ">
                  Torna alla home
                </a>
              </div>
            </form>

            <div class="card" style="
              margin-top:26px;
              background:rgba(255,255,255,.76);
              border:1px solid rgba(2,8,23,.07);
              box-shadow:none;
            ">
              <div class="h2" style="font-size:19px;margin:0">
                Non hai ancora un account?
              </div>

              <div class="p" style="margin-top:8px;line-height:1.55">
                """ + account_note + """
              </div>
              """ + invite_button + """

              <div class="login-register-grid" style="
                margin-top:17px;
                display:grid;
                grid-template-columns:1fr 1fr;
                gap:12px;
              ">
                """ + winery_button + studio_button + company_button + """
              </div>
            </div>
          </div>

          <aside style="
            padding:42px;
            background:
              radial-gradient(circle at 20% 20%, rgba(167,243,208,.55), transparent 34%),
              radial-gradient(circle at 80% 35%, rgba(191,219,254,.58), transparent 38%),
              linear-gradient(135deg,rgba(236,253,245,.92),rgba(239,246,255,.92));
            border-left:1px solid rgba(2,8,23,.06);
            display:flex;
            flex-direction:column;
            justify-content:center;
          ">
            <div style="
              background:rgba(255,255,255,.72);
              border:1px solid rgba(2,8,23,.08);
              border-radius:26px;
              padding:28px;
              box-shadow:0 24px 60px rgba(2,8,23,.08);
            ">
              <div style="
                font-size:13px;
                font-weight:900;
                letter-spacing:.12em;
                text-transform:uppercase;
                color:#0f766e;
              ">
                Etichette digitali, biglietti e QR
              </div>

              <div class="h2" style="font-size:28px;margin-top:10px;line-height:1.15">
                QR professionali per aziende, professionisti, cantine e studi grafici.
              </div>

              <div class="p" style="margin-top:12px;line-height:1.65">
                Un ambiente unico per creare, aggiornare e gestire etichette vino,
                biglietti da visita e QR per la tua attività.
              </div>

              <div style="display:grid;gap:12px;margin-top:22px">
                <div class="note" style="margin:0;background:rgba(255,255,255,.70)">
                  <b>Gestione lotti</b><br>
                  Dati sempre ordinati e aggiornabili.
                </div>

                <div class="note" style="margin:0;background:rgba(255,255,255,.70)">
                  <b>QR per la stampa</b><br>
                  File pronti per grafica, stampa e archivio.
                </div>

                <div class="note" style="margin:0;background:rgba(255,255,255,.70)">
                  <b>Cantina + studio</b><br>
                  Percorsi separati e collaborazione più chiara.
                </div>
              </div>
            </div>
          </aside>
        </div>
      </div>

      <style>
        @media (max-width: 860px) {
          section {
            padding:0 16px !important;
          }

          .login-grid {
            grid-template-columns: minmax(0, 1fr) !important;
          }

          .login-grid aside {
            border-left:0 !important;
            border-top:1px solid rgba(2,8,23,.06) !important;
            padding:28px !important;
          }

          .login-grid > div {
            padding:30px 22px !important;
          }

          .login-register-grid {
            grid-template-columns: 1fr !important;
          }
        }

        @media (max-width: 520px) {
          .login-grid form > div {
            grid-template-columns: minmax(0, 1fr);
          }

          .login-register-grid a {
            white-space:normal !important;
          }
        }
      </style>
    </section>
    """ + SHOW_HIDE_SCRIPT

    return HTMLResponse(page(
        title="QRFACILE · Accedi",
        subtitle="Accedi",
        body_html=expired_note + body.replace("__LOGIN_RETURN_PATH__", esc(safe_local_path(next, fallback="")), 1),
        actions_html=actions,
        msg=msg,
        err=err,
    ), headers={"Cache-Control": "private, no-store"})


@router.post("/login")
def login_post(
    request: Request,
    email: str = Form(...),
    password: str = Form(...),
    next: str = Form(""),
):
    _require_own_page(request)
    email = _clean_email(email)
    password = password or ""
    identity_hash = _login_identity_hash(email)
    client_ip = _login_client_ip(request)
    current_time = now()

    with pg() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            limited = _login_rate_limited(cur, identity_hash, client_ip, current_time)
            if not limited:
                # Count the attempt before checking the password, so the check runs
                # without locks and parallel attempts still cannot exceed the limit.
                cur.execute(
                    """INSERT INTO login_failures (identity_hash, client_ip, created_at)
                       VALUES (%s,%s,%s)""",
                    (identity_hash, client_ip, current_time),
                )
                cur.execute(
                    # to_jsonb: works before the vertical-modules migration adds last_module.
                    """SELECT id, email, pass_hash, role, email_verified, email_verification_required,
                              to_jsonb(users)->>'last_module' AS last_module
                       FROM users WHERE lower(email)=lower(%s) LIMIT 1""",
                    (email,),
                )
                u = cur.fetchone()
        conn.commit()

    if limited:
        return _login_page(err=LOGIN_LIMITED_MSG, next=next, request=request)

    # Verify a real hash even for unknown identities so the response
    # does not expose account existence through a cheap timing path.
    password_hash = u["pass_hash"] if u else INVALID_LOGIN_HASH
    try:
        ok = pbkdf2_sha256.verify(password, password_hash)
    except Exception:
        ok = False
    if not u or not ok:
        # Lo stesso messaggio nei due casi: non si dice mai se l'email è registrata.
        return _login_page(err="Email o password sbagliate", next=next, request=request)

    with pg() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute("DELETE FROM login_failures WHERE identity_hash=%s AND client_ip=%s", (identity_hash, client_ip))
        conn.commit()

    token = _create_session(int(u["id"]))

    next_url = page_after_login(u, next)
    resp = RedirectResponse(next_url, status_code=303)
    resp.set_cookie(
        key=COOKIE,
        value=token,
        httponly=True,
        max_age=SESSION_COOKIE_MAX_AGE_SECONDS,
        samesite="lax",
        secure=(request.url.scheme == "https" or _base_url(request).lower().startswith("https://")),
        path="/",
    )
    return resp


def _no_active_session(request: Request) -> bool:
    """True solo se è certo: con il database fermo si offre comunque l'uscita."""
    try:
        get_current_user(request)
    except HTTPException:
        return True
    except Exception:
        return not request.cookies.get(COOKIE)
    return False


@router.get("/logout", response_class=HTMLResponse)
def logout_page(request: Request):
    """Segnalibri e vecchie pagine arrivano qui: la visita non chiude la sessione, chiede conferma."""
    if _no_active_session(request):
        return HTMLResponse(page_public(
            title="QRFACILE · Uscita",
            subtitle="Uscita",
            body_html="""
        <div class="card" style="max-width:560px;margin:0 auto">
          <h1 class="h1">Non c’è un accesso attivo</h1>
          <div class="p" style="margin-top:10px">Su questo dispositivo non risulti collegato a nessun account.</div>
          <div class="row" style="margin-top:16px;gap:10px;flex-wrap:wrap">
            <a class="btn btn-primary" href="/login">Accedi</a>
          </div>
        </div>
        """,
            actions_html=top_actions(("/", "Home"), ("/support", "Assistenza")),
            robots="noindex,nofollow",
        ), headers={"Cache-Control": "no-store"})
    return HTMLResponse(page_public(
        title="QRFACILE · Uscita",
        subtitle="Uscita",
        body_html=f"""
        <div class="card" style="max-width:560px;margin:0 auto">
          <h1 class="h1">Vuoi uscire dal tuo account?</h1>
          <div class="p" style="margin-top:10px">Premi il pulsante per chiudere la sessione su questo dispositivo.</div>
          <div class="row" style="margin-top:16px;gap:10px;flex-wrap:wrap">
            {logout_form("Esci dall’account", "btn btn-primary")}
            <a class="btn" href="/app/start">Resta collegato</a>
          </div>
        </div>
        """,
        actions_html=top_actions(("/", "Home"), ("/support", "Assistenza")),
        robots="noindex,nofollow",
    ), headers={"Cache-Control": "no-store"})


# Dove si può tornare dopo l'uscita: il modulo manda il nome, mai un indirizzo.
LOGOUT_RETURNS = {"invito": "/login?next=/app/invite/resume"}
LOGOUT_BODY_MAX_BYTES = 1024
LOGOUT_BODY_SECONDS = 3


async def _logout_return(request: Request) -> str:
    """La pagina dopo l'uscita. Un modulo illeggibile, troppo grande o troppo lento non deve lasciare aperta la sessione."""
    require_csrf_or_same_origin(request)  # prima di leggere: da un altro sito non si aspetta nemmeno il modulo
    if not request.headers.get("content-type", "").lower().startswith("application/x-www-form-urlencoded"):
        return "/login"
    body = b""
    try:
        async with asyncio.timeout(LOGOUT_BODY_SECONDS):
            async for chunk in request.stream():
                body += chunk
                if len(body) > LOGOUT_BODY_MAX_BYTES:
                    return "/login"
        names = parse_qs(body.decode("utf-8")).get("ritorno") or [""]
    except (ClientDisconnect, TimeoutError, ValueError):
        return "/login"
    return LOGOUT_RETURNS.get(names[-1], "/login")


@router.post("/logout")
def logout(request: Request, target: str = Depends(_logout_return)):
    require_csrf_or_same_origin(request)
    token = (request.cookies.get(COOKIE) or "").strip()
    _delete_session(token)

    resp = RedirectResponse(target, status_code=303)
    resp.delete_cookie(COOKIE, path="/")
    return resp
