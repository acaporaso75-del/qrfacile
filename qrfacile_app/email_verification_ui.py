from __future__ import annotations

from urllib.parse import urlencode

from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from qrfacile_app.audit_core import write_audit_event
from qrfacile_app.auth_core import get_current_user
from qrfacile_app.auth_routes import page_after_login, signed_in_user
from qrfacile_app.csrf_core import csrf_input, require_csrf_or_same_origin
from qrfacile_app.navigation_security import safe_local_path
from qrfacile_app.services.email_verification import create_verification, verify_email
from qrfacile_app.ui_shell import esc, logout_form, page_public, top_actions

router = APIRouter(tags=["email-verification"])


def _base_url(request: Request) -> str:
    configured = str(getattr(request.app.state, "app_base_url", "") or "").rstrip("/")
    return configured or f"{request.url.scheme}://{request.headers.get('host', '')}".rstrip("/")


SEND_OUTCOMES = {
    "inviata": ("Email di verifica inviata di nuovo. Può servire qualche minuto.", ""),
    "errore": ("", "Non siamo riusciti a inviare l’email. Riprova tra poco o scrivi all’assistenza."),
    "limite": ("", "Hai chiesto troppe email in poco tempo. Riprova tra un’ora o scrivi all’assistenza."),
}


def _verification_page(request: Request, user: dict, *, next: str, outcome: str = "", status_code: int = 200) -> HTMLResponse:
    msg, err = SEND_OUTCOMES.get(outcome, ("", ""))
    body = f"""
    <div class='card'>
      <h1 class='h1'>Verifica il tuo indirizzo email</h1>
      <div class='p'>Per proteggere il tuo account ti abbiamo inviato un’email a <b>{esc(user.get('email',''))}</b>. Apri il link contenuto nel messaggio e poi torna qui.</div><div class='p' style='margin-top:8px'>Non la trovi? Controlla la cartella Spam o Promozioni, oppure chiedine una nuova.</div>
      <form method='post' action='/api/me/email-verification/resend' style='margin-top:16px'>
        {csrf_input(request)}
        <input type='hidden' name='next' value='{esc(next)}'>
        <button class='btn btn-primary' type='submit'>Invia di nuovo l'email</button>
      </form>
      <div class='row' style='margin-top:12px'>{logout_form("Esci")}</div>
    </div>
    """
    return HTMLResponse(
        page_public(title="QRFACILE · Verifica email richiesta", subtitle="Verifica email", body_html=body, msg=msg, err=err,
                    # Qui si è già entrati: accedere o registrarsi riporterebbe a questa pagina.
                    actions_html=top_actions(("/", "Home"), ("/support", "Assistenza"))),
        status_code=status_code,
    )


@router.get("/verify-email-required", response_class=HTMLResponse)
def verification_required_page(request: Request, next: str = "/app/start", esito: str = ""):
    user = get_current_user(request)
    next = safe_local_path(next, fallback="/app/start")
    if bool(user.get("email_verified")) or not bool(user.get("email_verification_required")):
        return RedirectResponse(next, status_code=303)
    return _verification_page(request, user, next=next, outcome=esito)


@router.get("/verify-email/{token}", response_class=HTMLResponse)
def verify_email_page(request: Request, token: str):
    try:
        result = verify_email(token)
        user = signed_in_user(request)
        actions = "<a class='btn' href='/'>Home</a>" if user else ""
        if user is None:
            text, button = "Ora puoi accedere a QRFACILE.", "<a class='btn btn-primary' href='/login'>Accedi</a>"
        elif int(user["id"]) == int(result["user_id"]):
            text = "Ora puoi usare QRFACILE."
            button = f'<a class="btn btn-primary" href="{esc(page_after_login(user))}">Vai alla tua area</a>'
        else:
            text = f"Qui è aperto un altro account, <b>{esc(user.get('email', ''))}</b>: esci e accedi con l’indirizzo appena confermato."
            button = logout_form("Esci e accedi", "btn btn-primary")
        body = f"<div class='card'><h1 class='h1'>Email verificata</h1><div class='p'>Il tuo indirizzo è stato confermato. {text}</div><div class='row' style='margin-top:14px'>{button}</div></div>"
        write_audit_event(action="email_verified", resource_type="user", resource_id=result["user_id"], request=request)
        return HTMLResponse(page_public(title="QRFACILE · Email verificata", subtitle="Verifica email", body_html=body, actions_html=actions))
    except HTTPException as exc:
        user = signed_in_user(request)
        advice = (
            "Il link vale 24 ore. Accedi e chiedi una nuova email."
            if exc.status_code == 410
            else "Forse è già stato usato, oppure ne hai ricevuto uno più recente: apri quello dell’ultima email."
        )
        button = "<a class='btn btn-primary' href='/verify-email-required'>Accedi e chiedi una nuova email</a>"
        if user and bool(user.get("email_verification_required")) and not bool(user.get("email_verified")):
            advice = advice.replace("Accedi e chiedi", "Chiedi")
            button = "<a class='btn btn-primary' href='/verify-email-required'>Chiedi una nuova email</a>"
        elif user:
            advice = "L’account aperto qui non ha bisogno di altre verifiche. Se il link era per un altro indirizzo, esci e accedi con quello."
            button = f'<a class="btn btn-primary" href="{esc(page_after_login(user))}">Vai alla tua area</a>'
        body = f"""
        <div class='card'>
          <h1 class='h1'>Verifica non riuscita</h1>
          <div class='p'>{esc(str(exc.detail))}</div>
          <div class='p' style='margin-top:8px'>{esc(advice)}</div>
          <div class='row' style='margin-top:14px'>{button}</div>
        </div>
        """
        headers = {"Vary": "Cookie", **({"Cache-Control": "private, no-store"} if user else {})}
        return HTMLResponse(
            page_public(title="QRFACILE · Verifica email", subtitle="Verifica email", body_html=body, area=page_after_login(user) if user else ""),
            status_code=exc.status_code, headers=headers,
        )


@router.post("/api/me/email-verification/resend")
def resend_verification(request: Request, csrf_token: str = Form(""), next: str = Form("")):
    require_csrf_or_same_origin(request, csrf_token)
    user = get_current_user(request)
    next = safe_local_path(next, fallback="/app/start")
    try:
        result = create_verification(user_id=int(user["id"]), base_url=_base_url(request))
    except HTTPException as exc:
        if exc.status_code != 429:
            raise
        return _verification_page(request, user, next=next, outcome="limite", status_code=429)
    write_audit_event(
        action="email_verification_requested",
        resource_type="user",
        resource_id=int(user["id"]),
        actor=user,
        request=request,
        metadata={"email_sent": bool(result.get("email_sent")), "already_verified": bool(result.get("already_verified"))},
    )
    if result.get("already_verified"):
        return RedirectResponse(next, status_code=303)
    query = urlencode({"esito": "inviata" if result.get("email_sent") else "errore", "next": next})
    return RedirectResponse(f"/verify-email-required?{query}", status_code=303)
