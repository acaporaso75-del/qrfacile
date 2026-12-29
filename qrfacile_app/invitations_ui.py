from __future__ import annotations

import hashlib
import hmac
import logging
import os
import re
from datetime import datetime, timezone
from urllib.parse import quote

from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from qrfacile_app.auth_core import get_current_user, require_any_role
from qrfacile_app.auth_routes import invite_link_left, page_after_login, signed_in_user
from qrfacile_app.csrf_core import csrf_input, require_csrf
from qrfacile_app.error_pages import wants_json
from qrfacile_app.modules.admin_ui import readable_time
from qrfacile_app.services.invitations import create_invitation, get_invitation, record_delivery, revoke_invitation_access, revoke_or_resend, token_hash
from qrfacile_app.services.transactional_email import send_text_email
from qrfacile_app.ui_shell import esc, logout_form, page, page_public, pill, top_actions

router = APIRouter(tags=["invitations"])
RESUME_COOKIE = "invite_resume"
SINGLE_EMAIL = re.compile(r"[^@\s,;:<>()\[\]\"\\]+@[^@\s,;:<>()\[\]\"\\]+")
logger = logging.getLogger("qrfacile.invitations")
TYPE_LABELS = {"studio":"Studio grafico","winery":"Cantina","collaborator":"Collaboratore interno","label":"Singola etichetta","wine":"Singolo vino"}
STATUS_LABELS = {"pending":("In attesa","blue"),"accepted":("Accettato","green"),"rejected":("Rifiutato","muted"),"expired":("Scaduto","warn"),"revoked":("Annullato","muted")}
COPY_SCRIPT = """<script>
document.addEventListener('click', function (event) {
  const button = event.target.closest('[data-copy-invite]');
  if (!button) return;
  const field = document.getElementById(button.dataset.copyInvite);
  field.focus();
  field.select();
  function done(copied) { button.textContent = copied ? 'Link copiato' : 'Link selezionato: copialo'; }
  function fallback() {
    let copied = false;
    try { copied = document.execCommand('copy'); } catch (error) { copied = false; }
    done(copied);
  }
  if (navigator.clipboard && window.isSecureContext) navigator.clipboard.writeText(field.value).then(function () { done(true); }, fallback);
  else fallback();
});
</script>"""


# I due numeri servono solo per un vino o un'etichetta. Senza script restano visibili: il titolo dice quando servono.
INVITE_FIELDS_SCRIPT = """<script>
(function () {
  const type = document.querySelector('.inviteForm select[name=invite_type]');
  function show() {
    document.querySelectorAll('[data-invite-for]').forEach(function (box) {
      box.hidden = box.dataset.inviteFor !== type.value;
      box.querySelector('input').disabled = box.hidden;
    });
  }
  type.addEventListener('change', show);
  window.addEventListener('pageshow', show);
  show();
})();
</script>"""


def _resume_value(invite_id: int) -> str:
    secret = (
        (os.getenv("SESSION_SECRET") or "").strip()
        or (os.getenv("CSRF_SECRET") or "").strip()
        or "dev"
    ).encode()
    value = str(int(invite_id))
    return value + "." + hmac.new(secret, value.encode(), hashlib.sha256).hexdigest()


def _resume_id(request: Request) -> int | None:
    value = request.cookies.get(RESUME_COOKIE) or ""
    try: raw_id, signature = value.split(".", 1)
    except ValueError: return None
    # Un cookie rovinato vale come nessun invito: solo cifre normali, e non più di quante ne tiene un id.
    if not (raw_id.isascii() and raw_id.isdecimal() and len(raw_id) <= 18): return None
    if not hmac.compare_digest(_resume_value(int(raw_id)).encode(), value.encode("utf-8", "replace")): return None
    return int(raw_id)


def opened_invite_type(request: Request, token: str = "") -> str:
    """Tipo dell'invito in attesa che questo browser ha già aperto, e del solo ``token`` se c'è; vuoto se non si sa."""
    invite_id = _resume_id(request)
    if not invite_id: return ""
    try: invite = _invite_by_id(invite_id)
    except HTTPException: return ""
    except Exception as exc:
        logger.warning("opened invitation not read: %s", type(exc).__name__)
        return ""
    if token and not hmac.compare_digest(token_hash(token), str(invite.get("token_hash") or "")): return ""
    return str(invite["invite_type"]) if current_status(invite) == "pending" else ""


def waiting_invite_value(link: str) -> str:
    """Riferimento firmato all'invito a cui porta questo link, se si può ancora rispondere; altrimenti vuoto."""
    _, _, _, invite_type, _, token = link.split("/")
    try: invite = get_invitation(token)
    except HTTPException: return ""
    except Exception as exc:
        logger.warning("invitation not read after registration: %s", type(exc).__name__)
        return ""
    return _resume_value(invite["id"]) if invite["status"] == "pending" and _link_matches(invite_type, invite) else ""


def _link_matches(invite_type: str, invite: dict) -> bool:
    return invite_type == invite["invite_type"] or (invite_type == "studio" and invite["invite_type"] in {"label","wine"})


def remember_invite(request: Request, response, value: str, *, max_age: int = 1800) -> None:
    """Lascia al browser il riferimento firmato all'invito, senza il codice del link."""
    response.set_cookie(RESUME_COOKIE,value,httponly=True,samesite="lax",secure=request.url.scheme=="https",max_age=max_age,path="/")


def keep_opened_invite(request: Request, response, *, max_age: int = 1800) -> None:
    """Fa durare ancora ``max_age`` secondi il riferimento che questo browser ha già."""
    invite_id = _resume_id(request)
    if invite_id: remember_invite(request,response,_resume_value(invite_id),max_age=max_age)


def current_status(invite: dict) -> str:
    """Un invito in attesa oltre la scadenza è scaduto anche se nessuno l'ha ancora aperto."""
    status = str(invite.get("status") or "pending")
    expires = invite.get("expires_at")
    return "expired" if status == "pending" and expires and expires <= datetime.now(timezone.utc) else status


def format_date(value) -> str:
    """Il giorno italiano, qualunque sia il fuso del database."""
    return readable_time(value)[:10]


def _current_user_or_none(request: Request):
    # signed_in_user aggiunge l'ultimo modulo usato: serve a «La tua area».
    try: return {**get_current_user(request), **(signed_in_user(request) or {})}
    except HTTPException as exc:
        if exc.status_code == 303: return None
        raise


def _status_copy(status: str) -> tuple[str, int]:
    return {
        "accepted": ("Invito già accettato", 200), "rejected": ("Invito rifiutato", 200),
        "expired": ("Questo invito è scaduto", 410), "revoked": ("Questo invito è stato revocato", 410),
    }.get(status, ("Invito non valido", 404))


def _company_note(needed: str, opening: str) -> str:
    """Un account azienda non può rispondere agli inviti: dice quale account serve e come uscire."""
    return f"""<div class='note note-err'>{opening} richiede un account {needed}. Sei entrato con un account azienda, che non può usarlo.</div>
      <div class='p' style='flex:1 1 100%'>Se hai già un account {needed}, chiedi a chi ti ha invitato di mandare l’invito a quell’indirizzo email. Altrimenti esci e registrati con un altro indirizzo.</div>
      {logout_form("Esci da questo account")}"""


def _landing(request: Request, invite: dict, token: str | None) -> HTMLResponse:
    status, user = str(invite["status"]), _current_user_or_none(request)
    if status != "pending":
        message, code = _status_copy(status)
        remedy = "<div class='p'>Chiedi a chi ti ha invitato di mandartene uno nuovo.</div>" if code != 200 else ""
        return HTMLResponse(page_public(title="QRFACILE · Invito", subtitle="Invito", body_html=f"<div class='card'><div class='h1'>{esc(message)}</div>{remedy}</div>", area=page_after_login(user) if user else ""), status_code=code, headers={"Vary": "Cookie"})
    perms = invite.get("permissions_json") or {}
    permission_names = [name for key,name in (("can_view","visualizzazione"),("can_edit","modifica"),("can_create","creazione"),("can_manage_labels","gestione etichette")) if perms.get(key)]
    target = {"studio":"collaborazione con la cantina","winery":"collaborazione con la tua cantina","label":"gestione di una singola etichetta","wine":"gestione di un singolo vino/lotto","collaborator":"collaborazione interna"}.get(invite["invite_type"],invite["invite_type"])
    if user:
        company = str(user.get("role") or "").lower() == "business"
        mismatch = str(user.get("email") or "").lower() != str(invite["invitee_email"]).lower()
        # Come uscire e tornare qui, senza dire a chi è destinato l'invito.
        # Il modulo dice solo il nome del ritorno: l'indirizzo lo sceglie il server (LOGOUT_RETURNS in auth_routes.py).
        wrong_account = f"""<div class='note note-err'>Questo invito è destinato a un altro indirizzo email.</div>
          <div class='p' style='flex:1 1 100%'>Esci e accedi con l’indirizzo che ha ricevuto l’invito: tornerai a questa pagina. Se non succede, riapri il link ricevuto.</div>
          <div id="invite-switch"><form class="logoutForm" method="post" action="/logout" style="display:contents">
            <input type="hidden" name="ritorno" value="invito"><button class="btn btn-primary" type="submit">Esci da questo account</button></form></div>"""
        actions = wrong_account if mismatch else _company_note("cantina" if invite["invite_type"] == "winery" else "studio o collaboratore", "Questo invito") if company else f"""
          <form method='post' action='/app/invite/decide'>{csrf_input(request)}<input type='hidden' name='decision' value='accept'><button class='btn btn-primary'>Accetta invito</button></form>
          <form method='post' action='/app/invite/decide'>{csrf_input(request)}<input type='hidden' name='decision' value='reject'><button class='btn'>Rifiuta</button></form>"""
    else:
        register_path = "/register-winery" if invite["invite_type"] == "winery" else "/register-studio"
        actions = f"<a class='btn btn-primary' href='/login?next=/app/invite/resume'>Accedi per accettare</a> <a class='btn' href='{register_path}?next=/app/invite/resume'>Registrati per accettare</a>"
        if invite["invite_type"] == "collaborator":
            # Non esiste una registrazione apposta: l'account studio ha gli stessi diritti di un collaboratore.
            actions += "<div class='note' style='flex:1 1 100%'>Se non hai un account, la registrazione crea un account Studio: in questa cantina avrai solo i permessi indicati qui sopra.</div>"
    body = f"""<section style='max-width:760px;margin:32px auto'><div class='card'>
      <div class='h1'>Sei stato invitato</div><div class='p'><b>{esc(invite['inviter_email'])}</b> ti invita per: {esc(target)}.</div>
      <div class='note'>Cantina: <b>{esc(invite.get('winery_name') or 'da registrare')}</b><br>Permessi: {esc(', '.join(permission_names) or 'nessuno')}<br>Scadenza: {format_date(invite['expires_at'])}<br>La pubblicazione resta sempre alla cantina.</div>
      <div class='row' style='margin-top:18px'>{actions}</div></div></section>"""
    response = HTMLResponse(page_public(title="QRFACILE · Invito",subtitle="Invito",body_html=body,
        # Accesso e registrazione stanno nella pagina, dove l'invito non si perde.
        actions_html=top_actions(("/", "Home"), ("/support", "Assistenza"))))
    remember_invite(request,response,_resume_value(invite["id"]))
    return response


def _not_remembered(request: Request, *, answered: bool = False) -> HTMLResponse:
    if wants_json(request): raise HTTPException(404,"Riferimento invito scaduto: riapri il link ricevuto")
    return _not_remembered_page(request,answered=answered)


def _not_remembered_page(request: Request, *, answered: bool) -> HTMLResponse:
    """Questo browser non ricorda alcun invito: la pagina, uguale per tutti gli inviti, dice come ritrovarlo."""
    user=_current_user_or_none(request)
    company=str((user or {}).get("role") or "").lower()=="business"
    link=invite_link_left(request) if answered else ""
    lost="<div class='note note-err'>La tua risposta non è stata registrata: la pagina è rimasta aperta troppo a lungo.</div>" if answered else ""
    if link:
        title,text,buttons="Riapri l’invito","Riaprilo da qui e rispondi di nuovo.",f"<a class='btn btn-primary' href='{esc(link)}'>Riapri l’invito</a>"
    else:
        title="Riapri il link dell’invito"
        text=("Per sicurezza questo browser ricorda un invito solo per poco tempo, e ora non ne ricorda nessuno. Cerca il messaggio con l’invito e apri di nuovo il link. "
              "Se non lo trovi, guarda anche nella cartella Spam oppure chiedi a chi ti ha invitato di mandartene uno nuovo.")
        if not user:
            text+=" Se hai già un account, accedi: nel Centro inviti vedi chi ti ha invitato."
            buttons="<a class='btn btn-primary' href='/login?next=/app/invitations'>Accedi</a>"
        elif company: buttons=""  # il Centro inviti non è per gli account azienda
        else:
            text+=" Nel Centro inviti vedi chi ti ha invitato."
            buttons="<a class='btn btn-primary' href='/app/invitations'>Centro inviti</a>"
    body=f"""<section style='max-width:760px;margin:32px auto'><div class='card'><h1 class='h1'>{title}</h1>{lost}
      <div class='p' style='margin-top:10px'>{text}</div>
      <div class='row' style='margin-top:18px'>{buttons}<a class='btn' href='/support'>Assistenza</a></div></div></section>"""
    return HTMLResponse(page_public(title="QRFACILE · Invito",subtitle="Invito",body_html=body,robots="noindex,nofollow",
        actions_html=top_actions(("/", "Home"), ("/support", "Assistenza"))),status_code=404,headers={"Vary":"Cookie","Cache-Control":"private, no-store"})


@router.get("/app/invite/{invite_type}/accept/{token}", response_class=HTMLResponse)
def typed_invitation_landing(request: Request, invite_type: str, token: str):
    invite = get_invitation(token)
    if not _link_matches(invite_type,invite):
        raise HTTPException(404,"Invito non valido")
    return _landing(request,invite,token)


@router.get("/app/invite/resume", response_class=HTMLResponse)
def resume_invitation(request: Request):
    invite_id = _resume_id(request)
    if not invite_id: return _not_remembered(request)
    from qrfacile_app.db import pg
    with pg() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT token_hash FROM invites WHERE id=%s",(invite_id,)); row=cur.fetchone()
    if not row: raise HTTPException(404,"Invito non valido")
    # Resume never reconstructs or exposes the raw token. Decisions resolve the signed invite id.
    invite = _invite_by_id(invite_id)
    return _landing(request,invite,None)


def _invite_by_id(invite_id: int) -> dict:
    from qrfacile_app.db import pg
    from psycopg.rows import dict_row
    with pg() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute("""SELECT i.*,w.name winery_name,u.email inviter_email FROM invites i LEFT JOIN wineries w ON w.id=i.winery_id JOIN users u ON u.id=i.inviter_user_id WHERE i.id=%s""",(invite_id,)); row=cur.fetchone()
    if not row: raise HTTPException(404,"Invito non valido")
    return dict(row)


@router.post("/app/invite/decide")
def invitation_decide(request: Request, decision: str=Form(...), csrf_token: str=Form("")):
    require_csrf(request,csrf_token); user=require_any_role(request,("studio","winery","admin"))
    invite_id=_resume_id(request)
    if not invite_id: return _not_remembered(request,answered=True)
    invite=_invite_by_id(invite_id)
    # The token is not retained in session/DB; use a transactional id-based decision path.
    from qrfacile_app.services.invitations import decide_invitation_by_id
    result=decide_invitation_by_id(invite_id=invite_id,user=user,decision=decision)
    response=RedirectResponse("/app/invitations?msg="+quote("Invito accettato correttamente" if result["status"]=="accepted" else "Invito rifiutato"),303)
    response.delete_cookie(RESUME_COOKIE,path="/"); return response


@router.post("/app/invitations/{invite_id}/revoke")
def revoke(request: Request,invite_id:int,csrf_token:str=Form("")):
    require_csrf(request,csrf_token); user=require_any_role(request,("winery","studio")); revoke_or_resend(invite_id=invite_id,actor=user)
    return RedirectResponse("/app/invitations?msg=Invito%20revocato",303)


def invite_link(request: Request, result: dict) -> str:
    base=(getattr(request.app.state,"app_base_url","") or f"{request.url.scheme}://{request.headers.get('host','')}").rstrip('/')
    return f"{base}/app/invite/{result['invite_type']}/accept/{result.pop('raw_token')}"


def _problem_page(user: dict, *, title: str, exc: HTTPException) -> HTMLResponse:
    return HTMLResponse(page(
        title=title,
        subtitle="Centro inviti",
        body_html=f"<div class='card'><div class='h1'>{esc(title)}</div><div class='p'>{esc(str(exc.detail))}</div><a class='btn' href='/app/invitations'>Centro inviti</a></div>",
        user_email=str(user.get("email") or ""),
        role=str(user.get("role") or ""),
    ),status_code=exc.status_code)


def link_page(user: dict, *, title: str, link: str, notice: str = "", back: tuple[str, str] = ("/app/invitations", "Centro inviti")) -> HTMLResponse:
    return HTMLResponse(page(
        title=title,
        subtitle="Condivisione sicura dell'accesso",
        body_html=f"<div class='card'><div class='h1'>{esc(title)}</div>{notice}<div class='p'>Questo link viene mostrato una sola volta.</div><input class='input' id='invite-link' style='margin-top:12px' readonly aria-label='Link di invito' value='{esc(link)}'><div class='row' style='margin-top:12px'><button type='button' class='btn btn-primary' data-copy-invite='invite-link' aria-live='polite'>Copia link</button><a class='btn' href='{esc(back[0])}'>{esc(back[1])}</a></div></div>{COPY_SCRIPT}",
        user_email=str(user.get("email") or ""),
        role=str(user.get("role") or ""),
        credits=user.get("credits") if isinstance(user.get("credits"), dict) else None,
    ),headers={"Cache-Control":"no-store"})


def _delivery_notice(recipient: str, sent: bool) -> str:
    if sent:
        return f"<div class='note' role='status'>Email inviata a <b>{esc(recipient)}</b>. Se non arriva, puoi mandare tu il link qui sotto.</div>"
    return f"<div class='note note-err' role='alert'>Email non inviata a <b>{esc(recipient)}</b>. Copia il link qui sotto e mandalo tu.</div>"


# L'invito annullato nello stesso istante in cui è nato questo: _create annulla il vecchio e registra il nuovo insieme.
# Uno annullato a mano prima, già scaduto o mai mandato a nessuno (nato con un'etichetta) non conta.
# Di uno copiato dalla vecchia tabella non si sa se l'email era partita: conta, anche scaduto se è proprio quello reinviato.
REPLACED_INVITE = """SELECT bool_or(old.last_sent_at IS NOT NULL) emailed
    FROM invites i
    JOIN audit_log a ON a.action='invitation_created' AND a.entity_type='invite' AND a.entity_id=i.id
     AND a.created_at > now()-interval '1 hour'
    JOIN invites old ON old.revoked_at=a.created_at AND old.id<>i.id AND old.status='revoked'
     AND old.inviter_user_id=i.inviter_user_id AND lower(old.invitee_email)=lower(i.invitee_email)
     AND old.invite_type=i.invite_type AND old.winery_id IS NOT DISTINCT FROM i.winery_id
     AND old.label_id IS NOT DISTINCT FROM i.label_id AND old.wine_id IS NOT DISTINCT FROM i.wine_id
    WHERE i.id=%s AND CASE WHEN old.audit_metadata->>'legacy_table'='studio_invites'
      THEN old.expires_at > old.revoked_at OR i.supersedes_invite_id=old.id
      ELSE old.expires_at > old.revoked_at AND (old.send_attempts > 0 OR old.last_sent_at IS NOT NULL) END"""
REPLACES_SENT = "Usa questo link: sostituisce quello che ti avevamo mandato prima."
REPLACES_MAYBE = "Se ti è già arrivato un altro link per questo invito, usa questo: il precedente non vale più."


def replaced_note(invite_id: int) -> str:
    """Che cosa dire del link precedente a chi riceve questo nuovo invito; vuoto se non ce n'era uno ancora valido."""
    from qrfacile_app.db import pg
    from psycopg.rows import dict_row
    try:
        with pg() as conn:
            with conn.cursor(row_factory=dict_row) as cur: cur.execute(REPLACED_INVITE,(invite_id,)); emailed=(cur.fetchone() or {}).get("emailed")
    except Exception as exc:
        # L'invito esiste già: per una frase in meno non si ferma l'email.
        logger.warning("replaced invitation not read: %s", type(exc).__name__)
        return ""
    if emailed is None: return ""
    if emailed: return REPLACES_SENT
    # L'email precedente non risulta partita: può essere ancora in viaggio, o il link può essere stato mandato a mano.
    return REPLACES_MAYBE


def _old_link_notice(*, was_sent: bool, note: str) -> str:
    """La stessa cosa dell'email, detta a chi invita: nulla se non risulta un link precedente ancora valido."""
    if was_sent or note==REPLACES_SENT: return "<div class='p'>Il link precedente non funziona più.</div>"
    if note==REPLACES_MAYBE: return "<div class='p'>Se avevi già mandato un altro link per questo invito, il precedente non vale più.</div>"
    return ""


def _send_invitation_email(*, invite: dict, link: str, replaces: bool = True, note: str = "") -> bool:
    recipient=str(invite["invitee_email"])
    if not SINGLE_EMAIL.fullmatch(recipient): return False
    winery=None if invite["invite_type"]=="winery" else invite.get("winery_name")
    sender=" ".join(str(winery or invite["inviter_email"]).split())
    try:
        sent,_=send_text_email(
            to_email=recipient,
            subject=f"{sender} ti invita a collaborare su QRFACILE",
            body=f"Buongiorno,\n\n{sender} ti invita a collaborare in QRFACILE.\n\nApri questo link per accettare o rifiutare:\n{link}\n\n{note + chr(10) * 2 if note else ''}Il link scade dopo 14 giorni{' e sostituisce quello ricevuto in precedenza' if replaces else ''}.\n\nSe non riconosci l'invito, ignoralo.\n",
        )
    except Exception as exc:
        logger.error("invitation email not sent: reason=%s", type(exc).__name__)
        return False
    return sent


@router.post("/app/invitations/{invite_id}/resend",response_class=HTMLResponse)
def resend(request: Request,invite_id:int,csrf_token:str=Form("")):
    require_csrf(request,csrf_token); user=require_any_role(request,("winery","studio"))
    try:
        result=revoke_or_resend(invite_id=invite_id,actor=user,resend=True)
    except HTTPException as exc:
        if exc.status_code not in (409,429): raise
        return _problem_page(user,title="Invito non reinviato",exc=exc)
    # The raw token goes only into this page and the email; never persist, log or audit it.
    link=invite_link(request,result)
    recipient=str(result["invitee_email"])
    # Se l'email di prima non risulta partita, decide replaced_note: frase prudente, frase su un altro invito o nessuna frase.
    was_sent=result["previous_sent"]
    note="" if was_sent else replaced_note(result["id"])
    sent=_send_invitation_email(invite=_invite_by_id(result["id"]),link=link,replaces=was_sent,note=note)
    record_delivery(invite_id=result["id"],sent=sent)
    return link_page(user,title="Nuovo link di invito",link=link,notice=_delivery_notice(recipient,sent)+_old_link_notice(was_sent=was_sent,note=note))


@router.post("/app/invitations/{invite_id}/access/revoke")
def revoke_access(request:Request,invite_id:int,csrf_token:str=Form("")):
    require_csrf(request,csrf_token); user=require_any_role(request,("winery","studio"))
    try:
        result=revoke_invitation_access(invite_id=invite_id,actor=user)
    except HTTPException as exc:
        if exc.status_code!=409: raise
        return _problem_page(user,title="Nessun accesso revocato",exc=exc)
    message="Accesso revocato"
    if result.get("access_retained"):
        message="Questo invito non dà più accesso, ma un altro invito valido o una tua assegnazione lo concede ancora: togli anche quello per chiuderlo del tutto"
    if result.get("pending_revoked"):
        message+=f". Annullati anche gli inviti in attesa: {result['pending_revoked']}"
    return RedirectResponse("/app/invitations?msg="+quote(message),303)


@router.get("/app/invitations",response_class=HTMLResponse)
def invitation_center(request:Request,msg:str=""):
    try: user=require_any_role(request,("winery","studio","admin"))
    except HTTPException as exc:
        if exc.status_code!=403 or str(get_current_user(request).get("role") or "").lower()!="business": raise
        # Il rifiuto resta: cambia solo la spiegazione, senza mostrare alcun invito.
        note=_company_note("studio o collaboratore","Il Centro inviti")
        user=signed_in_user(request) or get_current_user(request)  # con l'ultimo modulo usato
        return HTMLResponse(page_public(title="QRFACILE · Inviti",subtitle="Inviti",body_html=f"<div class='card'><h1 class='h1'>Inviti</h1>{note}</div>",robots="noindex,nofollow",area=page_after_login(user) if user else ""),status_code=403,headers={"Vary":"Cookie"})
    uid=int(user["id"])
    from qrfacile_app.db import pg
    from psycopg.rows import dict_row
    with pg() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute("""SELECT i.id,i.invite_type,i.invitee_email,i.status,i.expires_at,i.created_at,
                         i.inviter_user_id,i.permissions_json,i.winery_id,w.name winery_name,u.email inviter_email,
                         (SELECT NOT bool_or(g.active) FROM invitation_grants g WHERE g.invitation_id=i.id) access_closed,
                         EXISTS(SELECT 1 FROM studio_clients sc JOIN wineries own ON own.id=sc.winery_id
                                WHERE (sc.studio_user_id=%s AND sc.winery_id=i.winery_id)
                                   OR (sc.studio_user_id=i.inviter_user_id AND own.owner_user_id=%s)) can_open
                         FROM invites i LEFT JOIN wineries w ON w.id=i.winery_id JOIN users u ON u.id=i.inviter_user_id
                         WHERE i.inviter_user_id=%s OR i.recipient_user_id=%s OR lower(i.invitee_email)=lower(%s)
                         ORDER BY i.created_at DESC LIMIT 200""",(uid,uid,uid,uid,user["email"])); rows=[dict(r) for r in cur.fetchall()]
    cards=[]; resume_id=_resume_id(request)
    for item in rows:
        sent=int(item["inviter_user_id"])==uid
        # Reinvio e revoca sono riservati a cantina e studio: all'admin darebbero solo "accesso negato".
        manage=sent and str(user.get("role"))!="admin"
        status=current_status(item)
        actions=""
        resend_form=f"<form method='post' action='/app/invitations/{item['id']}/resend'>{csrf_input(request)}<button class='btn'>Reinvia</button></form>"
        if manage and status=="expired": actions=resend_form
        elif manage and status=="pending":
            actions=resend_form+f"<form method='post' action='/app/invitations/{item['id']}/revoke'>{csrf_input(request)}<button class='btn'>Revoca</button></form>"
        elif manage and status=="accepted" and not item["access_closed"]: actions=f"<form method='post' action='/app/invitations/{item['id']}/access/revoke'>{csrf_input(request)}<button class='btn'>Revoca accesso</button></form>"
        elif sent and not manage and status in ("pending","expired"):
            actions="<div class='note'>Da qui non puoi reinviarlo. Se serve ancora, l’invito lo manda la cantina dal suo Centro inviti.</div>"
        elif not sent and status=="pending":
            # Senza il riferimento lasciato dal link ricevuto l'invito non si può aprire: meglio dirlo.
            if resume_id==int(item["id"]): actions="<a class='btn btn-primary' href='/app/invite/resume'>Apri</a>"
            else: actions="<div class='note'>Per accettarlo apri il link che hai ricevuto. Se non lo trovi, chiedi a chi ti ha invitato di reinviarlo.</div>"
        elif not sent and status=="accepted" and item["can_open"] and not item["access_closed"]:
            if str(user.get("role"))=="winery": actions="<a class='btn btn-primary' href='/app/winery/settings#studi-grafici'>Vedi gli studi collegati</a>"
            else: actions=f"<a class='btn btn-primary' href='/studio/winery/{item['winery_id']}'>Apri la cantina</a>"
        label,tone=STATUS_LABELS.get(status,("Non disponibile","muted"))
        cards.append(f"<article class='card'><div class='h2'>{esc(TYPE_LABELS.get(item['invite_type'],'Invito'))} · {esc(item.get('winery_name') or 'Cantina da registrare')}</div><div class='p'>Mittente: {esc(item['inviter_email'])}<br>Destinatario: {esc(item['invitee_email'])}<br>Creato il {format_date(item['created_at'])} · scadenza {format_date(item['expires_at'])}</div><div class='p' style='margin-bottom:12px'>{pill(label,tone)}{' accesso revocato' if item['access_closed'] else ''}</div><div class='row'>{actions}</div></article>")
    create=""
    if str(user.get("role"))=="winery":
        create=f"""<form class='card inviteForm' method='post' action='/app/invitations' style='display:grid;gap:6px;margin-top:16px'>{csrf_input(request)}
          <div class='h2'>Nuovo invito</div>
          <div><label for='invite-email'>Email del destinatario</label><input class='input' type='email' id='invite-email' name='recipient_email' required></div>
          <div><label for='invite-type'>Tipo di invito</label><select class='input' id='invite-type' name='invite_type'><option value='studio'>Studio grafico</option><option value='collaborator'>Collaboratore interno</option><option value='wine'>Singolo vino</option><option value='label'>Singola etichetta</option></select></div>
          <div data-invite-for='wine'><label for='invite-wine'>Numero del vino, solo per un singolo vino</label><input class='input' type='number' id='invite-wine' name='wine_id'>
            <div class='p'>Apri la scheda del vino: è il numero nell’indirizzo della pagina, dopo «/app/wine/».</div></div>
          <div data-invite-for='label'><label for='invite-label'>Numero dell&#39;etichetta, solo per una singola etichetta</label><input class='input' type='number' id='invite-label' name='label_id'>
            <div class='p'>Lo trovi nella scheda del vino, accanto a «Etichetta #».</div></div>
          <div><label for='invite-preset'>Permessi</label><select class='input' id='invite-preset' name='preset'><option value='view'>Visualizzazione</option><option value='graphic'>Modifica grafica</option><option value='full'>Creazione e modifica</option></select></div>
          <button class='btn btn-primary' style='margin-top:12px'>Crea invito</button></form>{INVITE_FIELDS_SCRIPT}"""
    # All'admin e alla cantina il pulsante non serve: il primo non può invitare, la seconda ha il modulo qui sopra.
    start="<a class='btn btn-primary' href='/studio#studio-invite-form'>Invita una cantina</a>" if str(user.get("role"))=="studio" else ""
    empty=f"<div class='card'><div class='h2'>Nessun invito.</div><div class='p'>Qui troverai gli inviti mandati e ricevuti, con la scadenza e la risposta.</div><div class='row' style='margin-top:12px'>{start}</div></div>"
    body=f"<h1 class='h1'>Centro inviti</h1><div class='p'>Gli inviti che hai mandato e ricevuto. Il link si vede solo quando crei o reinvii un invito.</div>{create}<div style='display:grid;gap:12px;margin-top:16px'>{''.join(cards) or empty}</div>"
    return HTMLResponse(page(
        title="Centro inviti",
        subtitle="Inviti inviati e ricevuti",
        body_html=body,
        msg=msg,
        user_email=str(user.get("email") or ""),
        role=str(user.get("role") or ""),
        credits=user.get("credits") if isinstance(user.get("credits"), dict) else None,
    ))


@router.post("/app/invitations",response_class=HTMLResponse)
def create(request:Request,recipient_email:str=Form(...),invite_type:str=Form(...),preset:str=Form("view"),wine_id:int|None=Form(None),label_id:int|None=Form(None),csrf_token:str=Form("")):
    require_csrf(request,csrf_token); user=require_any_role(request,("winery",))
    from qrfacile_app.db import pg
    from psycopg.rows import dict_row
    with pg() as conn:
        with conn.cursor(row_factory=dict_row) as cur: cur.execute("SELECT id FROM wineries WHERE owner_user_id=%s",(user["id"],)); row=cur.fetchone()
    if not row: raise HTTPException(403,"Cantina non trovata")
    profiles={"view":{"can_view":True},"graphic":{"can_view":True,"can_edit":True,"can_manage_labels":True},"full":{"can_view":True,"can_edit":True,"can_create":True,"can_manage_labels":True}}
    try:
        result=create_invitation(invite_type=invite_type,inviter=user,recipient_email=recipient_email,winery_id=int(row["id"]),wine_id=wine_id,label_id=label_id,permissions=profiles.get(preset,{}))
    except HTTPException as exc:
        if exc.status_code not in (422,429): raise
        return _problem_page(user,title="Invito non creato",exc=exc)
    link=invite_link(request,result)
    sent=_send_invitation_email(invite=_invite_by_id(result["id"]),link=link,replaces=False,note=replaced_note(result["id"]))
    record_delivery(invite_id=result["id"],sent=sent)
    return link_page(user,title="Invito creato",link=link,notice=_delivery_notice(str(result["invitee_email"]),sent))
