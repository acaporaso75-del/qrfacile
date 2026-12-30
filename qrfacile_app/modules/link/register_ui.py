"""Registration for businesses and professionals (QRFacile Link customers).

Light on purpose: email, password, business name, Terms and Privacy. Billing
data is asked only before the first purchase (/app/billing-profile).
"""
from __future__ import annotations

import time
from urllib.parse import quote_plus

from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from passlib.hash import pbkdf2_sha256
from psycopg.rows import dict_row

from qrfacile_app.auth_routes import inline_registration, registration_feedback, registration_success
from qrfacile_app.csrf_core import csrf_input
from qrfacile_app.db import pg
from qrfacile_app.legal_core import record_registration_acceptances
from qrfacile_app.modules.switches import is_enabled
from qrfacile_app.password_policy import MAX_PASSWORD_LENGTH, MIN_PASSWORD_LENGTH, new_password_error
from qrfacile_app.services.email_verification import create_verification
from qrfacile_app.ui_shell import LINK_OFF, esc, page, page_public, top_actions

router = APIRouter()


def _closed_page() -> HTMLResponse:
    """With the module off, old links to this page still find an answer and the registrations that are open."""
    body = f"""
    <section class="card" style="max-width:640px">
      <h1 class="h2">Registrazione aziende non disponibile</h1>
      <p class="p">{LINK_OFF}, quindi per ora non si possono creare account aziendali.</p>
      <div class="row" style="gap:10px;flex-wrap:wrap;margin-top:12px">
        <a class="btn" href="/register-winery">Registrati come cantina</a>
        <a class="btn" href="/register-studio">Registrati come studio grafico</a>
        <a class="btn" href="/support">Scrivi all’assistenza</a>
      </div>
    </section>
    """
    return HTMLResponse(page_public(
        title="QRFACILE · Registrazione aziende",
        subtitle="Account per aziende e professionisti",
        body_html=body,
        actions_html=top_actions(("/login", "Accedi")),
        robots="noindex,follow",
    ))


def _back(message: str) -> RedirectResponse:
    return RedirectResponse(f"/register-business?err={quote_plus(message)}", status_code=303)


def _input(name: str, label: str, type_: str, autocomplete: str, hint: str = "") -> str:
    extra = f' minlength="{MIN_PASSWORD_LENGTH}" maxlength="{MAX_PASSWORD_LENGTH}"' if type_ == "password" else ""
    help_html = f'<p class="muted" style="font-size:14px;margin:2px 0 0">{esc(hint)}</p>' if hint else ""
    return (
        f'<div><label for="rb-{name}">{esc(label)}</label>'
        f'<input class="input" id="rb-{name}" name="{name}" type="{type_}" autocomplete="{autocomplete}" required{extra}>'
        f"{help_html}</div>"
    )


@router.get("/register-business", response_class=HTMLResponse)
def register_business_get(request: Request, err: str = "", msg: str = ""):
    if not is_enabled("link"):
        return _closed_page()
    body = f"""
    <section class="card" style="max-width:640px">
      <h2 class="h2">Crea il tuo account aziendale</h2>
      <p class="p">Per negozi, ristoranti, professionisti, associazioni: un QR che porta a un link,
      a un PDF, a una mini-pagina o al tuo biglietto da visita. Puoi cambiare il contenuto quando vuoi, il QR stampato resta lo stesso.</p>
      <form method="post" action="/register-business" data-login-next="" style="display:grid;gap:12px">
        {csrf_input(request)}
        {_input("business_name", "Nome dell'attività o tuo nome", "text", "organization")}
        {_input("email", "Email", "email", "email")}
        {_input("password", "Password", "password", "new-password", f"Almeno {MIN_PASSWORD_LENGTH} caratteri.")}
        {_input("password_confirm", "Conferma password", "password", "new-password")}
        <fieldset style="padding:16px;border:1px solid rgba(15,23,42,.14);border-radius:14px">
          <legend style="font-weight:800;padding:0 6px">Condizioni e privacy</legend>
          <div style="display:flex;gap:10px;align-items:flex-start">
            <input type="checkbox" id="rb-terms" name="terms_accepted" value="yes" required style="margin-top:4px">
            <label for="rb-terms">Ho letto e accetto i <a href="/terms" target="_blank" rel="noopener">Termini di servizio</a>.</label>
          </div>
          <div style="display:flex;gap:10px;align-items:flex-start;margin-top:10px">
            <input type="checkbox" id="rb-privacy" name="privacy_acknowledged" value="yes" required style="margin-top:4px">
            <label for="rb-privacy">Ho letto l'<a href="/privacy" target="_blank" rel="noopener">informativa privacy</a>. Non è un consenso marketing.</label>
          </div>
        </fieldset>
        <button class="btn btn-primary" type="submit">Crea account</button>
      </form>
      <script defer src="/static/register-inline.js?v=4"></script>
      <p class="p" style="margin-top:12px">Hai una cantina? <a href="/register-winery">Registrati come cantina</a>.</p>
    </section>
    """
    return HTMLResponse(page(
        title="QRFACILE · Registrazione aziende",
        subtitle="Account per aziende e professionisti",
        body_html=body,
        actions_html=top_actions(("/login", "Accedi")),
        msg=msg,
        err=err,
    ))


@router.post("/register-business")
def register_business_post(
    request: Request,
    email: str = Form(...),
    password: str = Form(...),
    password_confirm: str = Form(...),
    business_name: str = Form(...),
    terms_accepted: str = Form(""),
    privacy_acknowledged: str = Form(""),
):
    def back(message: str, field: str):
        if inline_registration(request):
            return registration_feedback(message, field)
        return _back(message)

    if not is_enabled("link"):
        if inline_registration(request):
            return registration_feedback(f"{LINK_OFF}, quindi per ora non si possono creare account aziendali.", "")
        return RedirectResponse("/register-business", status_code=303)
    email = (email or "").strip().lower()
    name = " ".join((business_name or "").split())[:120]
    if "@" not in email or len(email) > 254:
        return back("Email non valida", "email")
    policy_error = new_password_error(password or "")
    if policy_error:
        return back(policy_error, "password")
    if password != (password_confirm or ""):
        return back("Le password non coincidono", "password_confirm")
    if not name:
        return back("Indica il nome dell'attività", "business_name")
    if terms_accepted != "yes" or privacy_acknowledged != "yes":
        return back("Devi accettare i Termini e confermare la Privacy",
                    "terms_accepted" if terms_accepted != "yes" else "privacy_acknowledged")

    with pg() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            try:
                cur.execute(
                    """
                    INSERT INTO users (
                      email, pass_hash, role, display_name, created_at, email_verified, email_verification_required
                    )
                    VALUES (%s,%s,'business',%s,%s,0,TRUE)
                    RETURNING id
                    """,
                    (email, pbkdf2_sha256.hash(password), name, int(time.time())),
                )
                user_id = int(cur.fetchone()["id"])
            except Exception:
                conn.rollback()
                return back("Email già registrata", "email")
            record_registration_acceptances(cur, user_id=user_id, request=request)
        conn.commit()

    try:
        base_url = str(getattr(request.app.state, "app_base_url", "") or "").rstrip("/")
        if not base_url:
            base_url = f"{request.url.scheme}://{request.headers.get('host', '')}".rstrip("/")
        create_verification(user_id=user_id, base_url=base_url)
    except Exception:  # noqa: BLE001 - the account can resend from /verify-email-required
        pass
    return registration_success(request, "/login?created=1")
