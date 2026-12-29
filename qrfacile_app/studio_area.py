from __future__ import annotations

from urllib.parse import quote_plus

from qrfacile_app.pricing_config import QR_PACKS, HISTORICAL_QR_PACKS, wine_pack_label
from fastapi import APIRouter, Request, Form, HTTPException
from fastapi.responses import HTMLResponse, RedirectResponse
from psycopg.rows import dict_row

from qrfacile_app.auth_core import require_any_role
from qrfacile_app.csrf_core import csrf_input, require_csrf_or_same_origin
from qrfacile_app.checkout_ui import paypal_checkout_form, paypal_checkout_script
from qrfacile_app.db import pg
from qrfacile_app.g5_persona import is_collaborator
from qrfacile_app.g6_parole import label_type_name, language_words
from qrfacile_app.invitations_ui import STATUS_LABELS, current_status, format_date, invite_link, link_page, replaced_note
from qrfacile_app.services.collaboration_access import EXPORT_NOTE, studio_exportable_wines
from qrfacile_app.services.invitations import create_invitation, record_delivery
from qrfacile_app.services.transactional_email import send_text_email
from qrfacile_app.ui_shell import page, top_actions, pill, esc

router = APIRouter()


def _clean_email(email: str) -> str:
    """
    Rimuove spazi e caratteri invisibili.
    Esempio: 'acaporaso75 @gmail.com' -> 'acaporaso75@gmail.com'
    """
    return "".join((email or "").split()).strip().lower()


def _send_winery_invite_email(
    *,
    to_email: str,
    invite_link: str,
    studio_email: str,
    recommended_pack_label: str = "",
    collaborator: bool = False,
    note: str = "",
) -> tuple[bool, str]:
    """
    Invia email di invito da Studio -> Cantina.

    Non deve mai bloccare il flusso: se fallisce, l'invito resta creato
    e il link è copiabile dalla pagina Studio.
    """
    subject = "Invito QRFACILE per gestire i QR delle etichette vino"

    sender = "il collaboratore" if collaborator else "lo studio grafico"
    pack_text = ""
    if recommended_pack_label and recommended_pack_label != "-":
        pack_text = f"\nPiano suggerito: {recommended_pack_label}\n"

    note_text = f"\n{note}\n" if note else ""

    body = f"""Buongiorno,

{sender} {studio_email} ti ha invitato su QRFACILE.

QRFACILE è la piattaforma per gestire in modo ordinato le etichette digitali e i QR code dei vini:
- lotti
- dati obbligatori
- ingredienti, allergeni, valori nutrizionali e riciclo
- QR pronti per la stampa
- collaborazione tra cantina, studi grafici e collaboratori
{pack_text}
Per registrarti e collegare la tua cantina, apri questo link:

{invite_link}
{note_text}
Se non hai richiesto questo invito, puoi ignorare questa email.

QRFACILE
Il QR del vino, fatto semplice.
"""

    return send_text_email(to_email=to_email, subject=subject, body=body)


def _thumb_for_winery(cur, winery_id: int) -> str:
    """
    Se in futuro avrai logo_path in wineries lo usa, altrimenti placeholder.
    """
    try:
        cur.execute("SELECT logo_path FROM wineries WHERE id=%s LIMIT 1", (int(winery_id),))
        r = cur.fetchone() or {}
        lp = (r.get("logo_path") or "").strip()
        if lp:
            return f"/uploads/{lp}"
    except Exception:
        pass
    return "/static/img/placeholder_label.svg"


def _studio_can_access_winery(cur, studio_user_id: int, winery_id: int) -> dict | None:
    cur.execute(
        """
        SELECT sc.can_view, sc.can_edit, sc.can_create, COALESCE(sc.recommended_pack, '') AS recommended_pack, w.name
        FROM studio_clients sc
        JOIN wineries w ON w.id = sc.winery_id
        WHERE sc.studio_user_id=%s AND sc.winery_id=%s
        LIMIT 1
        """,
        (int(studio_user_id), int(winery_id)),
    )
    return cur.fetchone()


def _pack_label(value: str, compact: bool = False) -> str:
    value = (value or "").strip().lower()
    return wine_pack_label(value, compact) or ("Da valutare" if compact else "-")


def _permission_text(perm: dict) -> str:
    allowed = [word for key, word in (("can_view", "vedere"), ("can_edit", "modificare"), ("can_create", "creare")) if perm.get(key)]
    if not allowed:
        return "Nessun permesso attivo"
    return "Può " + (", ".join(allowed[:-1]) + " e " + allowed[-1] if len(allowed) > 1 else allowed[0])


@router.get("/studio", response_class=HTMLResponse)
def studio_dashboard(request: Request, msg: str = "", err: str = ""):
    user = require_any_role(request, ("studio", "admin"))
    uid = int(user["id"])
    role = (user.get("role") or "").lower().strip()

    with pg() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            if role == "admin":
                cur.execute(
                    """
                    SELECT
                      w.id AS winery_id,
                      w.name AS winery_name,
                      TRUE AS can_view,
                      TRUE AS can_edit,
                      TRUE AS can_create,
                      COUNT(DISTINCT qw.id) AS wines_count,
                      COUNT(DISTINCT wl.id) AS labels_count,
                      COUNT(DISTINCT wl.id) FILTER (WHERE wl.public_enabled) AS labels_public
                    FROM wineries w
                    LEFT JOIN qr_wines qw ON qw.winery_id = w.id
                    LEFT JOIN wine_labels wl ON wl.winery_id = w.id
                    GROUP BY w.id, w.name
                    ORDER BY lower(w.name)
                    LIMIT 300
                    """
                )
                wineries = cur.fetchall() or []

                cur.execute(
                    """
                    SELECT id, inviter_user_id, invitee_email, status, created_at, expires_at
                    FROM invites
                    WHERE invite_type='winery'
                    ORDER BY created_at DESC
                    LIMIT 50
                    """
                )
                invites = cur.fetchall() or []
            else:
                cur.execute(
                    """
                    SELECT
                      w.id AS winery_id,
                      w.name AS winery_name,
                      sc.can_view, sc.can_edit, sc.can_create, COALESCE(sc.recommended_pack, '') AS recommended_pack,
                      COUNT(DISTINCT wl.wine_id) AS wines_count,
                      COUNT(DISTINCT wl.id) AS labels_count,
                      COUNT(DISTINCT wl.id) FILTER (WHERE wl.public_enabled) AS labels_public
                    FROM studio_clients sc
                    JOIN wineries w ON w.id = sc.winery_id
                    LEFT JOIN label_collaborators lc
                      ON lc.collaborator_user_id = sc.studio_user_id
                     AND lc.active = TRUE AND lc.can_view = TRUE AND sc.can_view = TRUE
                    LEFT JOIN wine_labels wl ON wl.id = lc.wine_label_id AND wl.winery_id = sc.winery_id
                    WHERE sc.studio_user_id = %s
                    GROUP BY w.id, w.name, sc.can_view, sc.can_edit, sc.can_create, sc.recommended_pack
                    ORDER BY lower(w.name)
                    """,
                    (uid,),
                )
                wineries = cur.fetchall() or []

                cur.execute(
                    """
                    SELECT id, inviter_user_id, invitee_email, status, created_at, expires_at
                    FROM invites
                    WHERE invite_type='winery' AND inviter_user_id=%s
                    ORDER BY created_at DESC
                    LIMIT 50
                    """,
                    (uid,),
                )
                invites = cur.fetchall() or []

    actions = top_actions(
        ("/app/start", "Menu"),
        ("/app/billing", "Crediti"),
        ("/studio/settings", "Profilo Studio"),
        ("/logout", "Esci"),
    )

    total_wineries = len(wineries)
    active_invites = sum(current_status(i) == "pending" for i in invites)
    total_public_labels = sum(int(w.get("labels_public") or 0) for w in wineries)
    total_labels = sum(int(w.get("labels_count") or 0) for w in wineries)
    suggested_packs = [(w.get("recommended_pack") or "").strip().lower() for w in wineries if (w.get("recommended_pack") or "").strip()]
    suggested_plan = _pack_label(suggested_packs[0], compact=True) if suggested_packs else "Da valutare"

    cards_html = ""
    with pg() as conn:
        with conn.cursor(row_factory=dict_row) as cur2:
            for w in wineries:
                wid = int(w["winery_id"])
                thumb = _thumb_for_winery(cur2, wid)
                wines_n = int(w.get("wines_count") or 0)
                labels_n = int(w.get("labels_count") or 0)
                pub_n = int(w.get("labels_public") or 0)
                draft_n = max(labels_n - pub_n, 0)

                rp = (w.get("recommended_pack") or "").strip().lower()
                rp_label = _pack_label(rp, compact=True)

                cards_html += f"""
                <article class="card studioClientCard">
                  <div class="studioClientMain">
                    <div class="studioClientIdentity">
                      <img src="{thumb}" alt="" class="studioClientThumb">
                      <div style="min-width:0;flex:1">
                        <div class="studioClientKicker">Cantina</div>
                        <div class="h2">{esc(w.get("winery_name") or f"Cantina {wid}")}</div>
                        <div class="studioPerms">{_permission_text(w)}</div>
                      </div>
                    </div>

                    <div class="studioClientMetrics">
                      <div><span>Vini</span><b>{wines_n}</b></div>
                      <div><span>Etichette</span><b>{labels_n}</b></div>
                      <div><span>Pubbliche</span><b>{pub_n}</b></div>
                      <div><span>Bozze</span><b>{draft_n}</b></div>
                    </div>

                    <div class="studioClientSide">
                      {pill(f"Piano {rp_label}", "blue" if rp else "muted")}
                      <a class="btn btn-primary" href="/studio/winery/{wid}">Apri cantina</a>
                    </div>
                  </div>
                </article>
                """

    inv_rows = ""
    for i in invites:
        status = current_status(i)
        label, tone = STATUS_LABELS.get(status, ("Non disponibile", "muted"))
        resend = "-"
        # Il reinvio è riservato allo studio: all'admin il pulsante darebbe solo "accesso negato".
        if role != "admin" and status in ("pending", "expired") and int(i["inviter_user_id"]) == uid:
            resend = f"""
            <form method="post" action="/app/invitations/{int(i['id'])}/resend">
              {csrf_input(request)}<button class="btn" type="submit">Reinvia</button>
            </form>
            """
        inv_rows += f"""
        <tr role="row">
          <td role="cell" data-label="Email cantina">{esc(i.get("invitee_email") or "")}</td>
          <td role="cell" data-label="Stato">{pill(label, tone)}</td>
          <td role="cell" data-label="Creato">{format_date(i.get("created_at"))}</td>
          <td role="cell" data-label="Scadenza">{format_date(i.get("expires_at"))}</td>
          <td role="cell" data-label="Azioni">{resend}</td>
        </tr>
        """

    # Solo uno studio può invitare: all'admin il modulo risponderebbe sempre con un errore.
    invite_button = invite_html = ""
    if role != "admin":
        invite_button = '<a class="btn btn-primary" href="#studio-invite-form">Invita una cantina</a>'
        invite_html = f"""      <details class="studioGuide card">
        <summary>Guida rapida inviti e collegamento cantina</summary>
        <div class="p" style="margin-top:10px;line-height:1.55">
          Crea l’invito: QRFACILE manda l’email e ti mostra il link una sola volta, da copiare.
          Se lo perdi, premi Reinvia: ne riceverai uno nuovo.
          Quando la cantina si registra dal link, il collegamento con te viene creato automaticamente.
        </div>
        <div class="note studioGuideNote">
          Testo manuale: Ti invito su QRFACILE per gestire in modo ordinato etichette digitali e QR dei tuoi vini. Registrati dal link invito.
        </div>
      </details>

      <div class="card" id="studio-invite-form" style="margin-top:14px">
        <div class="studioSectionHead">
          <div>
            <div class="studioKicker">Nuovo cliente</div>
            <div class="h2">Invita una cantina</div>
          </div>
          <a class="btn" href="/app/billing">Crediti e piani</a>
        </div>

        <form method="post" action="/studio/invite" style="margin-top:12px">
          <div class="studioInviteForm">
            <div>
              <label for="invite-email">Email della cantina da invitare</label>
              <input class="input" id="invite-email" name="winery_email" placeholder="es. cantina@..." required>
            </div>
            <div>
              <label for="invite-mode">Permessi richiesti alla cantina</label>
              <select id="invite-mode" name="mode">
                <option value="both">Autorizza vista + modifica</option>
                <option value="view">Solo vista</option>
              </select>
            </div>
            <div>
              <label for="invite-pack">Pacchetto da suggerire alla cantina</label>
              <select id="invite-pack" name="recommended_pack">
                <option value="" selected>Da valutare dopo registrazione</option>
                {''.join(f'<option value="{key}">{esc(wine_pack_label(key))}</option>' for key in QR_PACKS)}
              </select>
            </div>

            <button class="btn btn-primary" type="submit">Invita una cantina</button>
          </div>
        </form>
        <div class="note" style="margin-top:12px">
          La cantina si collega a te quando accetta l’invito dal link ricevuto.
        </div>
      </div>"""

    body = f"""
    <section class="studioConsole">
      <div class="studioHero card">
        <div>
          <div class="studioKicker">{"Collaboratore" if is_collaborator(request) else "Studio grafico"}</div>
          <h1 class="h1">Area Studio</h1>
          <div class="p">
            Le cantine con cui lavori, le etichette che ti hanno assegnato e i tuoi inviti.
          </div>
          <div class="studioHeroActions">
            {invite_button}
            <a class="btn" href="/studio/settings">Profilo Studio</a>
          </div>
        </div>

        <div class="studioHeroStats">
          <div><span>Cantine collegate</span><b>{total_wineries}</b></div>
          <div><span>Inviti in attesa</span><b>{active_invites}</b></div>
          <div><span>Etichette pubblicate</span><b>{total_public_labels}</b></div>
          <div><span>Piano suggerito</span><b>{esc(suggested_plan)}</b></div>
        </div>
      </div>

{invite_html}

      <div class="studioSectionHead studioSectionTop">
        <div>
          <div class="studioKicker">Clienti</div>
          <div class="h2">Cantine collegate</div>
        </div>
        <div class="studioTotal">Cantine: {len(wineries)} · {"Etichette" if role == "admin" else "Etichette assegnate"}: {total_labels}</div>
      </div>

      <div class="studioClientGrid">
        {cards_html if cards_html else "<div class='card'><div class='p'>Nessuna cantina collegata.</div></div>"}
      </div>

      <div class="card" style="margin-top:14px">
        <div class="studioSectionHead">
          <div>
            <div class="studioKicker">Inviti</div>
            <div class="h2">Inviti recenti</div>
          </div>
          <a class="btn" href="/app/invitations">Centro inviti</a>
        </div>
        <div role="region" aria-label="Inviti alle cantine" tabindex="0" style="margin-top:12px;overflow:auto">
          <table class="studioInviteTable" role="table">
            <thead>
              <tr>
                <th>Email cantina</th>
                <th>Stato</th>
                <th>Creato</th>
                <th>Scadenza</th>
                <th>Azioni</th>
              </tr>
            </thead>
            <tbody role="rowgroup">
              {inv_rows if inv_rows else "<tr role='row'><td role='cell' colspan='5' class='muted'>Nessun invito.</td></tr>"}
            </tbody>
          </table>
        </div>
      </div>
    </section>

    <style>
      .studioConsole {{ max-width:1180px; margin:0 auto; }}
      .studioHero {{
        margin-top:14px;
        display:grid;
        grid-template-columns:minmax(0,1fr) 430px;
        gap:24px;
        align-items:center;
        background:linear-gradient(135deg,rgba(255,255,255,.98),rgba(248,252,250,.94));
        border:1px solid rgba(2,8,23,.08);
      }}
      .studioKicker {{ color:#0f766e; font-size:12px; font-weight:950; letter-spacing:.08em; text-transform:uppercase; margin-bottom:6px; }}
      .studioHeroActions {{ display:flex; gap:10px; flex-wrap:wrap; margin-top:16px; }}
      .studioHeroStats {{ display:grid; grid-template-columns:repeat(2,minmax(0,1fr)); gap:10px; }}
      .studioHeroStats div, .studioClientMetrics div {{ border:1px solid rgba(2,8,23,.07); background:rgba(255,255,255,.76); border-radius:18px; padding:14px; }}
      .studioHeroStats span, .studioClientMetrics span, .studioMetricGrid span {{ display:block; color:#64748b; font-size:12px; font-weight:900; }}
      .studioHeroStats b {{ display:block; margin-top:5px; font-size:25px; line-height:1.05; font-weight:950; }}
      .studioGuide {{ margin-top:14px; padding:15px 18px; }}
      .studioGuide summary {{ cursor:pointer; font-weight:950; color:#0f172a; }}
      .studioGuideNote {{ margin-top:10px; background:rgba(248,250,252,.86); }}
      .studioSectionHead {{ display:flex; justify-content:space-between; gap:14px; align-items:center; flex-wrap:wrap; }}
      .studioSectionTop {{ margin-top:18px; }}
      .studioTotal {{ color:#64748b; font-size:13px; font-weight:900; }}
      .studioInviteForm {{ display:grid; grid-template-columns:repeat(2,minmax(0,1fr)); gap:10px 14px; align-items:end; }}
      .studioInviteForm label {{ margin-top:0; }}
      .studioInviteForm .btn {{ justify-self:start; white-space:nowrap; }}
      .studioClientGrid {{ display:grid; gap:12px; margin-top:12px; }}
      .studioClientCard {{ padding:0; overflow:hidden; }}
      .studioClientMain {{ display:grid; grid-template-columns:minmax(280px,1fr) 440px auto; gap:16px; align-items:center; padding:16px; }}
      .studioClientIdentity {{ display:flex; gap:14px; align-items:center; min-width:0; }}
      .studioClientThumb {{ width:66px; height:66px; border-radius:16px; object-fit:cover; background:#eef2f7; border:1px solid var(--line); flex:0 0 auto; }}
      .studioClientKicker {{ color:#64748b; font-size:11px; font-weight:950; letter-spacing:.06em; text-transform:uppercase; }}
      .studioPerms {{ margin-top:7px; color:#64748b; font-size:12px; }}
      .studioClientMetrics {{ display:grid; grid-template-columns:repeat(4,minmax(0,1fr)); gap:8px; }}
      .studioClientMetrics b {{ display:block; margin-top:4px; font-size:22px; font-weight:950; }}
      .studioClientSide {{ display:flex; gap:10px; flex-wrap:wrap; justify-content:flex-end; align-items:center; }}
      .studioInviteTable th, .studioInviteTable td {{ vertical-align:top; }}
      @media(max-width:1050px) {{
        .studioHero, .studioClientMain, .studioInviteForm {{ grid-template-columns:1fr; }}
        .studioClientSide {{ justify-content:flex-start; }}
      }}
      @media(max-width:720px) {{
        /* One invitation under the other: five columns do not fit a phone. */
        .studioInviteTable thead {{ display:none; }}
        .studioInviteTable, .studioInviteTable tbody, .studioInviteTable tr, .studioInviteTable td {{ display:block; }}
        .studioInviteTable tr {{ padding:10px 0; border-bottom:1px solid var(--line); }}
        .studioInviteTable td {{ padding:5px 0; border:0; overflow-wrap:anywhere; }}
        .studioInviteTable td[data-label]::before {{ content:attr(data-label); display:block; color:#556377; font-size:12px; font-weight:850; }}
        .studioHeroStats, .studioClientMetrics {{ grid-template-columns:repeat(2,minmax(0,1fr)); }}
      }}
      @media(max-width:520px) {{
        .studioHeroStats, .studioClientMetrics {{ grid-template-columns:1fr; }}
        .studioHeroActions .btn, .studioInviteForm .btn {{ width:100%; }}
      }}
    </style>
    """

    return HTMLResponse(page(
        title="QRFACILE · Studio",
        subtitle="Area Studio",
        body_html=body,
        actions_html=actions,
        msg=msg,
        err=err,
        user_email=user.get("email", ""),
        role=user.get("role", ""),
        credits=None,
    ))


@router.post("/studio/invite", response_class=HTMLResponse)
def studio_invite(
    request: Request,
    winery_email: str = Form(...),
    mode: str = Form("both"),
    recommended_pack: str = Form(""),
):
    from qrfacile_app.csrf_core import require_csrf_or_same_origin
    require_csrf_or_same_origin(request)
    user = require_any_role(request, ("studio", "admin"))
    uid = int(user["id"])
    studio_email = (user.get("email") or "").strip().lower()

    winery_email = _clean_email(winery_email)
    mode = (mode or "both").strip().lower()
    recommended_pack = (recommended_pack or "").strip().lower()

    if recommended_pack not in ("", *QR_PACKS, "unlimited"):
        recommended_pack = ""

    if "@" not in winery_email or "." not in winery_email:
        return RedirectResponse("/studio?err=Email%20non%20valida%3A%20controlla%20l%27indirizzo%20e%20riprova", status_code=303)

    can_view = True
    can_edit = (mode == "both")
    can_create = (mode == "both")

    try:
        invitation = create_invitation(invite_type="winery", inviter=user,
            recipient_email=winery_email, winery_id=None,
            permissions={"can_view":can_view,"can_edit":can_edit,"can_create":can_create})
    except HTTPException as exc:
        if exc.status_code not in (422, 429):
            raise
        return RedirectResponse(f"/studio?err={quote_plus(str(exc.detail))}", status_code=303)
    invite_url = invite_link(request, invitation)

    recommended_label = _pack_label(recommended_pack)

    sent, _ = _send_winery_invite_email(
        to_email=winery_email,
        invite_link=invite_url,
        studio_email=studio_email,
        recommended_pack_label=recommended_label,
        collaborator=is_collaborator(request),
        note=replaced_note(invitation["id"]),
    )

    record_delivery(invite_id=invitation["id"], sent=sent)
    if sent:
        notice = "<div class='note note-ok' role='status'>Invito creato ed email inviata alla cantina. Se non arriva, manda tu il link qui sotto.</div>"
    else:
        notice = "<div class='note note-err' role='alert'>Invito creato. Email non inviata: copia il link qui sotto e mandalo tu.</div>"
    return link_page(user, title="Invito alla cantina", link=invite_url, notice=notice, back=("/studio", "Area Studio"))


@router.post("/studio/winery/{winery_id}/recommended-pack")
def studio_winery_recommended_pack(
    request: Request,
    winery_id: int,
    recommended_pack: str = Form(""),
):
    require_csrf_or_same_origin(request)
    user = require_any_role(request, ("studio", "admin"))
    uid = int(user["id"])
    role = (user.get("role") or "").lower().strip()

    recommended_pack = (recommended_pack or "").strip().lower()

    if recommended_pack not in ("", *QR_PACKS, "unlimited"):
        recommended_pack = ""

    with pg() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            if role == "admin":
                cur.execute("SELECT id FROM wineries WHERE id=%s LIMIT 1", (int(winery_id),))
                if not cur.fetchone():
                    return RedirectResponse("/studio?err=Cantina%20non%20trovata", status_code=303)

                return RedirectResponse(
                    f"/studio/winery/{int(winery_id)}?err=Il%20suggerimento%20piano%20va%20salvato%20dallo%20studio%20o%20collaboratore%20collegato",
                    status_code=303,
                )

            perm = _studio_can_access_winery(cur, uid, int(winery_id))
            if not perm:
                return RedirectResponse("/studio?err=Accesso%20negato%3A%20chiedi%20alla%20cantina%20di%20collegarti", status_code=303)

            cur.execute(
                """
                UPDATE studio_clients
                SET recommended_pack=%s
                WHERE studio_user_id=%s
                  AND winery_id=%s
                """,
                (recommended_pack or None, uid, int(winery_id)),
            )

            conn.commit()

    return RedirectResponse(
        f"/studio/winery/{int(winery_id)}?msg=Piano%20suggerito%20aggiornato",
        status_code=303,
    )


@router.get("/studio/winery/{winery_id}", response_class=HTMLResponse)
def studio_winery(request: Request, winery_id: int, msg: str = "", err: str = ""):
    user = require_any_role(request, ("studio", "admin"))
    uid = int(user["id"])
    role = (user.get("role") or "").lower().strip()

    with pg() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            if role == "admin":
                cur.execute("SELECT name FROM wineries WHERE id=%s LIMIT 1", (int(winery_id),))
                wr = cur.fetchone()
                if not wr:
                    raise HTTPException(404, "Cantina non trovata")
                perm = {"name": wr.get("name") or "Cantina", "can_view": True, "can_edit": True, "can_create": True}
            else:
                perm = _studio_can_access_winery(cur, uid, int(winery_id))
                if not perm:
                    return RedirectResponse("/studio?err=Accesso%20negato%3A%20chiedi%20alla%20cantina%20di%20collegarti", status_code=303)

            if role == "admin":
                cur.execute(
                    """
                    SELECT
                      wl.id AS label_id,
                      wl.label_type,
                      wl.language,
                      wl.public_enabled,
                      qw.id AS wine_id,
                      qw.wine_name,
                      qw.lot,
                      qw.vintage
                    FROM wine_labels wl
                    JOIN qr_wines qw ON qw.id = wl.wine_id
                    WHERE wl.winery_id=%s
                    ORDER BY wl.id DESC
                    LIMIT 300
                    """,
                    (int(winery_id),),
                )
            else:
                cur.execute(
                    """
                    SELECT
                      wl.id AS label_id,
                      wl.label_type,
                      wl.language,
                      wl.public_enabled,
                      qw.id AS wine_id,
                      qw.wine_name,
                      qw.lot,
                      qw.vintage
                    FROM label_collaborators lc
                    JOIN wine_labels wl ON wl.id = lc.wine_label_id
                    JOIN qr_wines qw ON qw.id = wl.wine_id
                    JOIN studio_clients sc ON sc.studio_user_id = lc.collaborator_user_id
                     AND sc.winery_id = wl.winery_id AND sc.can_view = TRUE
                    WHERE lc.collaborator_user_id=%s
                      AND lc.active=TRUE
                      AND lc.can_view=TRUE
                      AND wl.winery_id=%s
                    ORDER BY wl.id DESC
                    LIMIT 300
                    """,
                    (uid, int(winery_id)),
                )
            labels = cur.fetchall() or []
            exportable = None if role == "admin" else studio_exportable_wines(cur, uid)

    actions = top_actions(
        ("/studio", "← Studio"),
        ("/app/dashboard", "Dashboard"),
        ("/logout", "Esci"),
    )

    label_total = len(labels)
    label_public = len([l for l in labels if l.get("public_enabled")])
    label_draft = max(label_total - label_public, 0)

    label_cards = ""
    for l in labels:
        status_text = "Pubblica" if l.get("public_enabled") else "Bozza"
        status_tone = "green" if l.get("public_enabled") else "muted"
        export_action, export_note = "", f'<div class="note" style="margin-top:10px">{EXPORT_NOTE}</div>'
        if exportable is None or int(l["wine_id"]) in exportable:
            export_action = f'<a class="btn" href="/app/wine/{int(l["wine_id"])}?tab=export">Scarica QR</a>'
            export_note = ""
        label_cards += f"""
        <article class="card studioLabelCard">
          <div class="studioLabelMain">
            <div style="min-width:0;flex:1">
              <div class="studioKicker">Etichetta #{int(l['label_id'])}</div>
              <div class="h2">{esc(l.get("wine_name") or "Senza nome")}</div>
              <div class="studioLabelMeta">
                <span>Lotto <b>{esc(l.get("lot") or "-")}</b></span>
                {"<span>Annata <b>" + esc(l.get("vintage") or "") + "</b></span>" if l.get("vintage") else ""}
              </div>
              <div class="row" style="margin-top:10px;gap:8px;flex-wrap:wrap">
                {pill(label_type_name(l.get("label_type")) or "-", "green")}
                {pill(language_words(l.get("language")) or "-", "warn")}
                {pill(status_text, status_tone)}
              </div>
              {export_note}
            </div>

            <div class="studioLabelActions">
              <a class="btn" href="/app/wine/{int(l['wine_id'])}?tab=images">Immagini</a>
              {export_action}
              <a class="btn btn-primary" href="/app/label/{int(l['label_id'])}">Apri etichetta</a>
            </div>
          </div>
        </article>
        """

    current_pack = (perm.get("recommended_pack") or "").strip().lower()
    if current_pack and not wine_pack_label(current_pack):
        current_pack = ""

    def _sel_pack(v: str) -> str:
        return "selected" if current_pack == v else ""

    options = [(key, _sel_pack(key)) for key in QR_PACKS]
    if current_pack in HISTORICAL_QR_PACKS or current_pack == "unlimited":
        options.append((current_pack, "selected"))

    old_pack_html = ""
    if current_pack == "unlimited":
        old_pack_html = paypal_checkout_form(
            request,
            pack="unlimited",
            billing_winery_id=int(winery_id),
            button_class="btn",
            disabled=True,
            disabled_label="Vecchio pacchetto non acquistabile online",
            style="margin-top:12px",
        ) + paypal_checkout_script()

    # Il suggerimento lo salva solo lo studio collegato: all'admin risponderebbe sempre con un errore.
    plan_html = ""
    if role != "admin":
        plan_html = f"""      <div class="card studioPlanCard">
        <div class="studioSectionHead">
          <div>
            <div class="studioKicker">Piano consigliato</div>
            <div class="h2">Suggerimento commerciale</div>
          </div>
          {pill(wine_pack_label(current_pack) or "Da valutare", "blue" if current_pack else "muted")}
        </div>

        <form method="post" action="/studio/winery/{int(winery_id)}/recommended-pack" style="margin-top:12px">
          <div class="studioPlanForm">
            <select name="recommended_pack" aria-label="Pacchetto consigliato per la cantina">
              <option value="" {_sel_pack("")}>Da valutare</option>
              {''.join(f'<option value="{key}" {selected}>{esc(wine_pack_label(key))}</option>' for key, selected in options)}
            </select>
            <button class="btn btn-primary" type="submit">Salva suggerimento</button>
          </div>
        </form>

        <div class="note">La cantina vede il suggerimento nella pagina dei suoi acquisti.</div>
        {old_pack_html}
      </div>"""

    no_labels = "Questa cantina non ha ancora etichette."
    if role != "admin":
        no_labels = "Nessuna etichetta assegnata. Per lavorarci chiedi alla cantina di assegnartene una."

    body = f"""
    <section class="studioWineryWorkspace">
      <div class="card studioWineryHero">
        <div>
          <div class="studioKicker">Cantina</div>
          <h1 class="h1">{esc(perm.get('name') or 'Cantina')}</h1>
          <div class="studioPerms">{_permission_text(perm)}</div>
          <div class="studioHeroActions">
            <a class="btn btn-primary" href="#studio-labels">Apri etichette</a>
            <a class="btn" href="/app/dashboard">Dashboard lotti</a>
          </div>
        </div>

        <div class="studioMetricGrid">
          <div><span>Etichette assegnate</span><b>{label_total}</b></div>
          <div><span>Pubbliche</span><b>{label_public}</b></div>
          <div><span>Bozze</span><b>{label_draft}</b></div>
          <div><span>Piano</span><b>{esc(wine_pack_label(current_pack) or "Da valutare")}</b></div>
        </div>
      </div>

{plan_html}

      <div class="studioSectionHead studioSectionTop" id="studio-labels">
        <div>
          <div class="studioKicker">Operatività</div>
          <div class="h2">Etichette assegnate</div>
        </div>
        <div class="studioTotal">{label_total} totali · {label_public} pubbliche</div>
      </div>

      <div class="studioLabelGrid">
        {label_cards if label_cards else f"<div class='card'><div class='p'>{no_labels}</div></div>"}
      </div>
    </section>

    <style>
      .studioWineryWorkspace {{ max-width:1180px; margin:0 auto; }}
      .studioWineryHero {{ margin-top:14px; display:grid; grid-template-columns:minmax(0,1fr) 430px; gap:24px; align-items:center; background:linear-gradient(135deg,rgba(255,255,255,.98),rgba(248,252,250,.94)); border:1px solid rgba(2,8,23,.08); }}
      .studioKicker {{ color:#0f766e; font-size:12px; font-weight:950; letter-spacing:.08em; text-transform:uppercase; margin-bottom:6px; }}
      .studioPerms {{ margin-top:8px; color:#64748b; font-size:12px; }}
      .studioHeroActions {{ display:flex; gap:10px; flex-wrap:wrap; margin-top:16px; }}
      .studioMetricGrid {{ display:grid; grid-template-columns:repeat(2,minmax(0,1fr)); gap:10px; }}
      .studioMetricGrid div {{ border:1px solid rgba(2,8,23,.07); background:rgba(255,255,255,.76); border-radius:18px; padding:14px; }}
      .studioMetricGrid b {{ display:block; margin-top:5px; font-size:22px; line-height:1.08; font-weight:950; }}
      .studioSectionHead {{ display:flex; justify-content:space-between; gap:14px; align-items:center; flex-wrap:wrap; }}
      .studioSectionTop, .studioPlanCard, .studioLabelGrid {{ margin-top:14px; }}
      .studioTotal {{ color:#64748b; font-size:13px; font-weight:900; }}
      .studioPlanForm {{ display:flex; gap:10px; flex-wrap:wrap; align-items:end; }}
      .studioPlanForm select {{ max-width:360px; }}
      .studioLabelGrid {{ display:grid; gap:12px; }}
      .studioLabelCard {{ padding:0; overflow:hidden; }}
      .studioLabelMain {{ display:flex; justify-content:space-between; gap:14px; align-items:center; flex-wrap:wrap; padding:16px; }}
      .studioLabelMeta {{ display:flex; gap:8px; flex-wrap:wrap; margin-top:8px; color:#64748b; font-size:13px; font-weight:800; }}
      .studioLabelMeta span {{ display:inline-flex; gap:4px; }}
      .studioLabelActions {{ display:flex; gap:10px; flex-wrap:wrap; justify-content:flex-end; }}
      @media(max-width:920px) {{ .studioWineryHero {{ grid-template-columns:1fr; }} .studioLabelActions {{ justify-content:flex-start; }} }}
      @media(max-width:560px) {{ .studioMetricGrid {{ grid-template-columns:1fr; }} .studioHeroActions .btn, .studioLabelActions .btn, .studioPlanForm .btn {{ width:100%; }} }}
    </style>
    """

    return HTMLResponse(page(
        title="QRFACILE · Studio · Cantina",
        subtitle="Cantina",
        body_html=body,
        actions_html=actions,
        msg=msg,
        err=err,
        user_email=user.get("email", ""),
        role=user.get("role", ""),
        credits=None,
    ))
