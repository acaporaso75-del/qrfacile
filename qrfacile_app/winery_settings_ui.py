import time
from fastapi import APIRouter, Request, Form, HTTPException
from fastapi.responses import HTMLResponse, RedirectResponse
from psycopg.rows import dict_row

from qrfacile_app.auth_core import require_any_role
from qrfacile_app.csrf_core import csrf_input, require_csrf
from qrfacile_app.db import pg
from qrfacile_app.modules.admin_ui import readable_time
from qrfacile_app.services.invitations import SAME_MOMENT_SECONDS
from qrfacile_app.fiscal_profile import normalized_italian_fiscal_profile
from qrfacile_app.ui_shell import page, top_actions, pill, esc

router = APIRouter()


def now() -> int:
    return int(time.time())


def _get_winery_id_for_user(cur, user_id: int) -> int:
    cur.execute("SELECT id FROM wineries WHERE owner_user_id=%s LIMIT 1", (int(user_id),))
    r = cur.fetchone()
    if not r:
        raise HTTPException(403, "Cantina non trovata per questo utente")
    return int(r["id"])


def _italian_day(value) -> str:
    """Solo il giorno, letto in Italia: a ridosso della mezzanotte può essere quello dopo."""
    return readable_time(value)[:10]


def _preset_name(can_view: bool, can_edit: bool, can_create: bool) -> str:
    if can_view and can_edit and can_create:
        return "Accesso completo"
    if can_view and can_edit and not can_create:
        return "Solo grafica"
    if can_view and (not can_edit) and (not can_create):
        return "Solo vista"
    return "Personalizzato"


def _access_mode(can_view: bool, can_edit: bool, can_create: bool) -> str:
    if can_edit or can_create:
        return "Può modificare"
    if can_view:
        return "Solo vedere"
    return "Collegato, senza permessi"


def _fiscal_errors(values: dict, detail: str) -> dict[str, str]:
    """Spiega accanto al campo giusto il motivo del rifiuto deciso da fiscal_profile."""
    if detail.startswith("Completa il profilo"):
        messages = {"name": "Scrivi la ragione sociale.", "billing_address": "Scrivi l'indirizzo di fatturazione.",
                    "city": "Scrivi la città."}
        return {field: text for field, text in messages.items() if not values[field].strip()}
    for words, field, text in (
        ("Partita IVA", "vat", "La partita IVA non è valida: controlla le 11 cifre."),
        ("CAP", "billing_cap", "Il CAP deve avere 5 cifre."),
        ("Provincia", "province", "Scrivi la sigla della provincia: 2 lettere, per esempio BN."),
        ("SDI", "sdi", "Scrivi il codice SDI di 7 caratteri oppure una PEC valida."),
    ):
        if words in detail:
            return {field: text}
    return {}


def _fiscal_fields(values: dict, errors: dict[str, str]) -> str:
    fields = (
        ("name", "Ragione sociale", 'name="name" autocomplete="section-billing billing organization" required', ""),
        ("vat", "Partita IVA", 'name="vat" inputmode="numeric" required', ""),
        ("sdi", "Codice SDI", 'name="sdi" maxlength="7"', ""),
        ("pec", "PEC", 'name="pec" type="email" autocomplete="section-pec email"', ""),
        ("billing_address", "Indirizzo di fatturazione", 'name="billing_address" autocomplete="section-billing billing address-line1" required', "wide"),
        ("city", "Città", 'name="city" autocomplete="section-billing billing address-level2" required', ""),
        ("billing_cap", "CAP", 'name="billing_cap" inputmode="numeric" autocomplete="section-billing billing postal-code" maxlength="5" required', ""),
        ("province", "Provincia", 'name="province" autocomplete="section-billing billing address-level1" maxlength="2" required', ""),
    )
    notes = {"name": "Questo nome compare anche sulle etichette digitali."}
    html = ""
    first_error = next((field for field, *_ in fields if field in errors), "")
    for field, label, attributes, css in fields:
        described, extra = [], ""
        if field in errors:
            described.append(f"fiscal-{field}-err")
            extra += f'<span class="wineryFieldError" id="fiscal-{field}-err">{esc(errors[field])}</span>'
        if field in notes:
            described.append(f"fiscal-{field}-note")
            extra += f'<span class="wineryFieldNote" id="fiscal-{field}-note">{esc(notes[field])}</span>'
        state = ' aria-invalid="true"' if field in errors else ""
        state += f' aria-describedby="{" ".join(described)}"' if described else ""
        state += " autofocus" if field == first_error else ""
        html += f"""
            <div class="{css}"><label for="fiscal-{field}">{label}</label>
              <input class="input" id="fiscal-{field}" {attributes}{state} value="{esc(str(values.get(field) or ''))}">{extra}</div>"""
    return html


def _load_invites(cur, winery_id: int | None, role: str) -> list[dict]:
    if role == "admin" or winery_id is None:
        return []

    cur.execute(
        """
        SELECT i.id, i.invitee_email, i.permissions_json, i.created_at, i.expires_at
        FROM invites i
        JOIN wineries w ON w.id=i.winery_id AND w.owner_user_id=i.inviter_user_id
        WHERE i.winery_id=%s AND i.target_role='studio' AND i.status='pending' AND i.expires_at>now()
        ORDER BY i.created_at DESC
        LIMIT 50
        """,
        (int(winery_id),),
    )
    return cur.fetchall() or []


def _workflow_state(rows: list[dict], invites: list[dict]) -> tuple[str, str, int]:
    if not rows and not invites:
        return (
            "Nessuno studio o collaboratore collegato",
            "Invita qualcuno quando vuoi aprire una collaborazione.",
            0,
        )
    if not rows:
        return (
            "Invito inviato",
            "Lo studio deve accettare l'invito prima di diventare operativo.",
            1,
        )
    if any(bool(r.get("can_edit")) or bool(r.get("can_create")) for r in rows):
        return (
            "Collaborazione operativa",
            "Almeno uno studio o collaboratore collegato può lavorare sulle etichette.",
            4,
        )
    if any(bool(r.get("can_view")) for r in rows):
        return (
            "Permessi attivi",
            "Chi è collegato può vedere le informazioni consentite.",
            3,
        )
    return (
        "Collegamento creato",
        "Il collegamento esiste, ma i permessi operativi non sono attivi.",
        2,
    )


def _workflow_timeline(active_idx: int) -> str:
    steps = [
        ("Nessun collegamento", "Punto di partenza"),
        ("Invito inviato", "Email a chi hai invitato"),
        ("Collegamento creato", "Invito accettato"),
        ("Permessi attivi", "Vista, modifica o creazione"),
        ("Collaborazione operativa", "Pronto sulle etichette"),
    ]
    items = ""
    for idx, (label, detail) in enumerate(steps):
        state = "done" if idx < active_idx else ("active" if idx == active_idx else "")
        items += f"""
        <div class="wineryTimelineStep {state}">
          <span>{idx + 1}</span>
          <b>{esc(label)}</b>
          <small>{esc(detail)}</small>
        </div>
        """
    return f'<div class="wineryTimeline">{items}</div>'


def _invite_card(inv: dict, token_html: str) -> str:
    permissions = inv.get("permissions_json") or {}
    preset = _preset_name(*(bool(permissions.get(key)) for key in ("can_view", "can_edit", "can_create")))
    number = int(inv["id"])
    return f"""
    <article class="card wineryInvitePending">
      <div class="wineryInvitePendingMain">
        <div class="wineryStudioKicker">Invito in attesa</div>
        <div class="h2">{esc(inv.get("invitee_email") or "-")}</div>
        <div class="p">Creato il {_italian_day(inv.get("created_at"))} · valido fino al {_italian_day(inv.get("expires_at"))}</div>
        <div class="p wineryPendingExplain">Lo studio potrà lavorare solo dopo aver accettato. Se ha perso il link, premi Reinvia: ne riceverà uno nuovo.</div>
      </div>
      <div class="wineryInvitePendingMeta">
        {pill("Non ancora collegato", "blue")}
        <span>{esc(preset)}</span>
        <div class="wineryInviteActions">
          <form method="post" action="/app/invitations/{number}/resend">{token_html}<button class="btn" type="submit">Reinvia</button></form>
          <form method="post" action="/app/invitations/{number}/revoke">{token_html}<button class="btn" type="submit">Revoca</button></form>
        </div>
      </div>
    </article>
    """


# Come chiamare chi è collegato: solo parole, nessun permesso dipende da qui. Un invito vale se la sua concessione
# è attiva e riguarda il collegamento di oggi; quando gli indizi non bastano il tipo resta vuoto.
# La parentesi resta aperta: chi la usa può aggiungere una condizione sulla concessione.
_VALID_COLLABORATOR = """EXISTS (
    SELECT 1 FROM invites i JOIN invitation_grants g ON g.invitation_id=i.id AND g.active
    WHERE i.status='accepted' AND i.invite_type='collaborator' AND i.winery_id=sc.winery_id
      AND i.accepted_by_user_id=sc.studio_user_id AND g.permissions->>'link_id'=sc.id::text"""
_VALID_STUDIO = f"""EXISTS (
    SELECT 1 FROM invites i
    WHERE i.status='accepted' AND i.winery_id=sc.winery_id
      AND ((i.invite_type='studio' AND i.accepted_by_user_id=sc.studio_user_id)
        OR (i.invite_type='winery' AND i.inviter_user_id=sc.studio_user_id))
      AND (EXISTS (SELECT 1 FROM invitation_grants g WHERE g.invitation_id=i.id AND g.active)
        OR NOT EXISTS (SELECT 1 FROM invitation_grants g WHERE g.invitation_id=i.id))
      AND (sc.created_at IS NULL OR extract(epoch FROM i.accepted_at) >= sc.created_at - {SAME_MOMENT_SECONDS}))"""
_KIND_SQL = f"""CASE
    WHEN lower(u.role)='collaborator' THEN 'collaborator'
    WHEN NOT EXISTS (SELECT 1 FROM invites i WHERE i.status='accepted' AND i.invite_type='collaborator'
                       AND i.winery_id=sc.winery_id AND i.accepted_by_user_id=sc.studio_user_id) THEN 'studio'
    WHEN {_VALID_COLLABORATOR} AND g.permissions->'before' IS NULL) AND NOT {_VALID_STUDIO} THEN 'collaborator'
    WHEN {_VALID_STUDIO} AND NOT {_VALID_COLLABORATOR}) THEN 'studio'
    ELSE '' END"""
_KIND_WORDS = {
    "collaborator": ("Collaboratore collegato", "il collaboratore", "questo collaboratore", "CO"),
    "studio": ("Studio collegato", "lo studio", "questo studio", "SG"),
}
_KIND_UNSURE = ("Studio o collaboratore collegato", "lo studio o collaboratore", "questo studio o collaboratore", "SC")


def _load_rows(cur, winery_id: int | None, role: str) -> list[dict]:
    if role == "admin" and winery_id is None:
        cur.execute(
            f"""
            SELECT
              sc.id,
              sc.winery_id,
              w.name AS winery_name,
              sc.studio_user_id,
              u.email AS studio_email,
              {_KIND_SQL} AS kind,
              COALESCE(s.company_name,'') AS company_name,
              sc.can_view,
              sc.can_edit,
              sc.can_create,
              sc.created_at
            FROM studio_clients sc
            JOIN wineries w ON w.id = sc.winery_id
            JOIN users u ON u.id = sc.studio_user_id
            LEFT JOIN studios s ON s.user_id = u.id
            ORDER BY sc.created_at DESC
            LIMIT 300
            """
        )
        return cur.fetchall() or []

    cur.execute(
        f"""
        SELECT
          sc.id,
          sc.winery_id,
          w.name AS winery_name,
          sc.studio_user_id,
          u.email AS studio_email,
          {_KIND_SQL} AS kind,
          COALESCE(s.company_name,'') AS company_name,
          sc.can_view,
          sc.can_edit,
          sc.can_create,
          sc.created_at
        FROM studio_clients sc
        JOIN wineries w ON w.id = sc.winery_id
        JOIN users u ON u.id = sc.studio_user_id
        LEFT JOIN studios s ON s.user_id = u.id
        WHERE sc.winery_id=%s
        ORDER BY sc.created_at DESC
        """,
        (int(winery_id),),
    )
    return cur.fetchall() or []


def _linked_title(rows: list[dict]) -> str:
    kinds = {r.get("kind") for r in rows}
    if not rows:
        return "Nessuno studio o collaboratore collegato"
    if len(rows) == 1:
        return _KIND_WORDS.get(rows[0].get("kind"), _KIND_UNSURE)[0]
    return {"collaborator": "Collaboratori collegati", "studio": "Studi collegati"}.get(
        kinds.pop() if len(kinds) == 1 else "", "Studi e collaboratori collegati")


def _row_card(r: dict, csrf_html: str) -> str:
    linked_title, subject, target, initials = _KIND_WORDS.get(r.get("kind"), _KIND_UNSURE)
    preset = _preset_name(bool(r["can_view"]), bool(r["can_edit"]), bool(r["can_create"]))
    access_mode = _access_mode(bool(r["can_view"]), bool(r["can_edit"]), bool(r["can_create"]))
    created = _italian_day(r.get("created_at"))
    sc_id = int(r["id"])
    studio_email = (r.get("studio_email") or "").strip() or "-"
    company_name = (r.get("company_name") or "").strip()
    winery_name = (r.get("winery_name") or "").strip() or "-"

    display_name = company_name if company_name else studio_email
    subline = studio_email if company_name else ""

    perm_items = [
        ("Vedere", "consulta etichette e materiali", bool(r.get("can_view"))),
        ("Modificare", "lavora su contenuti e grafica", bool(r.get("can_edit"))),
        ("Creare", "avvia nuove etichette", bool(r.get("can_create"))),
    ]
    perms_html = "".join(
        [
            f"""
            <span class="wineryPerm {'on' if enabled else 'off'}">
              <b>{esc(label)}</b>
              <small>{esc(detail if enabled else 'non consentito')}</small>
            </span>
            """
            for label, detail, enabled in perm_items
        ]
    )

    return f"""
    <article class="card wineryStudioCard">
      <div class="wineryStudioTop">
        <div class="wineryStudioIdentity">
          <div class="wineryStudioAvatar">{initials}</div>
          <div style="min-width:0;flex:1">
            <div class="wineryStudioKicker">{linked_title}</div>
            <div class="h2">{esc(display_name)}</div>
            {f'<div class="p wineryStudioEmail">{esc(subline)}</div>' if subline else ''}
          </div>
        </div>

        <div class="wineryStudioStatus">
          {pill("Collegamento attivo", "green")}
          <span>Dal {esc(created)}</span>
        </div>
      </div>

      <div class="wineryStudioBody">
        <div class="wineryStudioMeta">
          <div>
            <span>Accesso attuale</span>
            <b>{esc(access_mode)}</b>
          </div>
          <div>
            <span>Profilo permessi</span>
            <b>{esc(preset)}</b>
          </div>
          <div>
            <span>Cantina</span>
            <b>{esc(winery_name)}</b>
          </div>
        </div>

        <div class="wineryPermBox">
          <div class="wineryBoxTitle">Cosa può fare {subject}</div>
          <div class="wineryPermGrid">
            {perms_html}
          </div>
          <div class="wineryControlNote">
            La cantina mantiene il controllo finale e può revocare l'accesso in qualsiasi momento.
          </div>
        </div>
      </div>

      <div class="wineryStudioActions">
        <form method="post" action="/app/settings/studios/set" class="wineryPresetForm">
          {csrf_html}
          <input type="hidden" name="sc_id" value="{sc_id}">
          <label>Gestisci permessi</label>
          <select aria-label="Gestisci permessi" name="preset">
            <option value="graphic">Solo grafica</option>
            <option value="full">Accesso completo</option>
            <option value="view">Solo vista</option>
          </select>
          <button class="btn" type="submit">Salva permessi</button>
        </form>

        <form method="post" action="/app/settings/studios/revoke" onsubmit="return confirm('Revocare il collegamento operativo a {target}?');">
          {csrf_html}
          <input type="hidden" name="sc_id" value="{sc_id}">
          <button class="btn wineryRevokeBtn" type="submit">Revoca accesso</button>
        </form>
      </div>
    </article>
    """


def _page_impl(request: Request, msg: str = "", err: str = "", *, fiscal_values: dict | None = None,
               fiscal_errors: dict[str, str] | None = None, status_code: int = 200) -> HTMLResponse:
    user = require_any_role(request, ("winery", "admin"))
    uid = int(user.get("id") or user.get("user_id"))
    role = (user.get("role") or "").lower().strip()

    with pg() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            winery_id = None
            winery_name = ""
            winery_profile = {}
            if role != "admin":
                winery_id = _get_winery_id_for_user(cur, uid)
                cur.execute("SELECT * FROM wineries WHERE id=%s LIMIT 1", (int(winery_id),))
                wr = cur.fetchone() or {}
                winery_profile = wr
                winery_name = (wr.get("name") or "").strip()

            rows = _load_rows(cur, winery_id, role)
            invites = _load_invites(cur, winery_id, role)

    actions = top_actions(
        ("/app/dashboard", "Dashboard"),
        ("/app/new-label", "Nuova etichetta"),
        ("/app/labels/search", "Ricerca"),
        ("/app/start", "Menu"),
        ("/logout", "Esci"),
    )

    msg_text = msg or ""
    msg_arg = msg_text if msg_text else ""

    workflow_title, workflow_copy, workflow_idx = _workflow_state(rows, invites)
    timeline_html = _workflow_timeline(workflow_idx)
    primary_cta_label = "Gestisci collegamenti" if rows else "Invita studio"
    primary_cta_href = "#studios-collegati" if rows else "#invite-studio"
    primary_cta = f'<a class="btn btn-primary" href="{esc(primary_cta_href)}">{esc(primary_cta_label)}</a>'
    if role == "admin" and not rows:
        # Il modulo di invito c'è solo nella pagina della cantina.
        primary_cta = '<div class="p">L’invito lo manda la cantina dal suo account.</div>'
        if not invites:
            workflow_copy = "Qui compariranno i collegamenti creati dalle cantine."
    linked_section_title = _linked_title(rows)

    if role == "admin":
        page_heading = "Studi e collaboratori autorizzati"
        title = "QRFACILE · Studi e collaboratori autorizzati"
        subtitle = "Admin · Studi e collaboratori autorizzati"
        intro = """
        <div class="p">
          Vista admin dei collegamenti tra cantine, studi e collaboratori. Ogni riquadro mostra chi è collegato,
          da quando e con quali permessi.
        </div>
        """
    else:
        page_heading = "Impostazioni cantina"
        title = "QRFACILE · Impostazioni cantina"
        subtitle = "Dati, fatturazione, studi e collaboratori"
        intro = f"""
        <div class="p">
          La cantina <b>{esc(winery_name or '-')}</b> decide chi entra, cosa può fare e può
          revocare sempre l'accesso. Studi e collaboratori lavorano, la cantina mantiene il controllo finale.
        </div>
        """

    if rows:
        cards = "".join(_row_card(r, csrf_input(request)) for r in rows)
    else:
        cards = """
        <div class="card wineryEmptyCard">
          <div class="h2">Nessuno studio o collaboratore collegato</div>
          <div class="p">
            Qui compariranno nome, data collegamento, permessi e revoca accesso.
          </div>
        </div>
        """

    pending_invites_html = "".join(_invite_card(i, csrf_input(request)) for i in invites)
    if pending_invites_html:
        pending_invites_html = f"""
        <div class="wineryPendingList">
          <div class="wineryStudioKicker">Inviti in attesa</div>
          {pending_invites_html}
        </div>
        """

    invite_box = ""
    if role != "admin":
        invite_btn_class = "btn btn-primary" if not rows else "btn"
        invite_btn_label = "Invita studio" if not rows else "Invia altro invito"
        invite_box = f"""
        <div class="card wineryInviteBox" id="invite-studio">
          <div class="wineryStudioKicker">Nuova collaborazione</div>
          <div class="h2">Invita uno studio</div>
          <div class="p" style="margin-top:8px">
            Scegli l'email e i permessi iniziali. Dopo l'accettazione potrai cambiarli o revocarli.
          </div>
          <div class="p">Per invitare un collaboratore apri il <a href="/app/invitations">Centro inviti</a>.</div>
          <form method="post" action="/app/settings/studios/invite" class="wineryInviteForm">
            <div>
              <label>Email studio</label>
              <input aria-label="Email studio" class="input" type="email" name="studio_email" placeholder="studio@grafica.it" required>
            </div>
            <div>
              <label>Permessi iniziali</label>
              <select aria-label="Permessi iniziali" name="preset">
                <option value="view">Solo vista</option>
                <option value="graphic" selected>Solo grafica</option>
                <option value="full">Accesso completo</option>
              </select>
            </div>
            <button class="{invite_btn_class}" type="submit">{invite_btn_label}</button>
          </form>
        </div>
        """

    fiscal_box = ""
    if role != "admin":
        fiscal_fields = _fiscal_fields(winery_profile if fiscal_values is None else fiscal_values, fiscal_errors or {})
        fiscal_box = f"""
        <nav class="wineryJump" aria-label="In questa pagina">
          <a class="btn" href="#profilo-fiscale">Dati e fatturazione</a>
          <a class="btn" href="#studi-grafici">Studi e collaboratori</a>
        </nav>
        <div class="card" id="profilo-fiscale" style="margin-top:14px">
          <div class="wineryStudioKicker">Dati e fatturazione</div>
          <h2 class="h2">Profilo fiscale</h2>
          <div class="p" style="margin-top:8px">
            Questi dati vengono salvati nell'ordine al momento dell'acquisto. La verifica formale
            non sostituisce il controllo ufficiale della posizione fiscale.
          </div>
          <form method="post" action="/app/winery/settings/fiscal" class="wineryFiscalForm" style="margin-top:14px">
            {csrf_input(request)}
            {fiscal_fields}
            <label>Paese<input class="input" value="Italia" disabled><input type="hidden" name="billing_country" value="IT"></label>
            <div class="wide"><button class="btn btn-primary" type="submit">Salva profilo fiscale</button></div>
          </form>
        </div>
        """

    body = f"""
    <section class="wineryStudioWrap">
      <h1 class="h1">{page_heading}</h1>
      {fiscal_box}

      <div class="card wineryStudioHero" id="studi-grafici">
        <div>
          <div class="wineryStudioKicker">Collaborazione con studi e collaboratori</div>
          <h2 class="h2">{esc(workflow_title)}</h2>
          <div class="p wineryWorkflowCopy">{esc(workflow_copy)}</div>
          {intro}
          <div class="wineryHeroActions">
            {primary_cta}
          </div>
        </div>

        <div class="wineryHeroPanel">
          <div><span>Studi e collaboratori</span><b>{len(rows)}</b></div>
          <div><span>Inviti in attesa</span><b>{len(invites)}</b></div>
          <div><span>Controllo finale</span><b>Cantina</b></div>
        </div>
      </div>

      <div class="card wineryTimelineCard">
        <div class="wineryStudioKicker">Avanzamento</div>
        {timeline_html}
      </div>

      <div class="wineryControlGrid">
        <div class="note">
          <b>Chi è collegato</b><br>
          Nome, email e data sono sempre visibili nel riquadro del collegamento.
        </div>
        <div class="note">
          <b>Cosa può fare</b><br>
          I permessi distinguono chiaramente vedere, modificare e creare.
        </div>
        <div class="note">
          <b>Revoca sempre disponibile</b><br>
          La cantina può interrompere il collegamento in qualsiasi momento.
        </div>
      </div>

      {pending_invites_html}
      {invite_box}

      <div class="card winerySectionHead" id="studios-collegati">
        <div>
          <div class="wineryStudioKicker">Collegamenti operativi</div>
          <div class="h2">{esc(linked_section_title)}</div>
        </div>
        <div class="wineryTotal">Totale: <b>{len(rows)}</b></div>
      </div>

      <div class="wineryStudioList">
        {cards}
      </div>
    </section>

    <style>
      .wineryStudioWrap {{ max-width:1180px; margin:0 auto; }}
      .wineryStudioHero {{ margin-top:14px; display:grid; grid-template-columns:minmax(0,1fr) 340px; gap:22px; align-items:center; background:linear-gradient(135deg,rgba(255,255,255,.98),rgba(248,252,250,.94)); border:1px solid rgba(2,8,23,.08); }}
      .wineryStudioKicker {{ color:#0f766e; font-size:12px; font-weight:950; letter-spacing:.08em; text-transform:uppercase; margin-bottom:6px; }}
      .wineryWorkflowCopy {{ margin-top:8px; font-weight:850; color:#0f172a; }}
      .wineryHeroActions {{ display:flex; gap:10px; flex-wrap:wrap; margin-top:14px; }}
      .wineryHeroPanel {{ display:grid; gap:10px; }}
      .wineryHeroPanel div, .wineryStudioMeta div {{ border:1px solid rgba(2,8,23,.07); background:rgba(255,255,255,.78); border-radius:14px; padding:14px; }}
      .wineryHeroPanel span, .wineryStudioMeta span {{ display:block; color:#64748b; font-size:12px; font-weight:900; }}
      .wineryHeroPanel b, .wineryStudioMeta b {{ display:block; margin-top:5px; color:#0f172a; font-size:18px; font-weight:950; }}
      .wineryTimelineCard {{ margin-top:14px; }}
      .wineryTimeline {{ display:grid; grid-template-columns:repeat(5,minmax(0,1fr)); gap:8px; }}
      .wineryTimelineStep {{ position:relative; border:1px solid rgba(2,8,23,.08); border-radius:14px; padding:12px; background:#fff; min-height:96px; }}
      .wineryTimelineStep span {{ width:26px; height:26px; border-radius:999px; display:flex; align-items:center; justify-content:center; background:#e2e8f0; color:#334155; font-size:12px; font-weight:950; }}
      .wineryTimelineStep b {{ display:block; margin-top:10px; color:#0f172a; font-size:13px; font-weight:950; }}
      .wineryTimelineStep small {{ display:block; margin-top:4px; color:#64748b; font-size:11px; font-weight:800; line-height:1.35; }}
      .wineryTimelineStep.done span, .wineryTimelineStep.active span {{ background:#0f766e; color:#fff; }}
      .wineryTimelineStep.active {{ border-color:rgba(15,118,110,.32); background:rgba(240,253,250,.82); }}
      .wineryControlGrid {{ display:grid; grid-template-columns:repeat(3,minmax(0,1fr)); gap:12px; margin-top:14px; }}
      .wineryInviteBox, .winerySectionHead, .wineryPendingList {{ margin-top:14px; }}
      .wineryFiscalForm {{ display:grid; grid-template-columns:repeat(2,minmax(0,1fr)); gap:12px; }}
      .wineryFiscalForm label {{ display:grid; gap:6px; margin:0; color:#334155; font-size:13px; font-weight:900; }}
      .wineryFiscalForm .wide {{ grid-column:1/-1; }}
      .wineryFiscalForm label[for] {{ margin:0 0 6px; }}
      .wineryFieldNote, .wineryFieldError {{ display:block; margin-top:6px; font-size:13px; line-height:1.4; font-weight:700; color:var(--muted); }}
      .wineryFieldError {{ color:#9f1239; }}
      .wineryFiscalForm [aria-invalid] {{ border-color:#9f1239; }}
      .wineryJump {{ display:flex; gap:10px; flex-wrap:wrap; margin-top:14px; }}
      #profilo-fiscale {{ scroll-margin-top:160px; }}
      .wineryInviteForm {{ display:grid; grid-template-columns:minmax(220px,1fr) 260px auto; gap:10px; align-items:end; margin-top:14px; }}
      .wineryInviteForm label {{ display:block; margin-bottom:6px; color:#64748b; font-size:12px; font-weight:950; }}
      .wineryInvitePending {{ display:flex; justify-content:space-between; gap:14px; align-items:center; margin-top:8px; }}
      .wineryInvitePendingMain {{ min-width:0; }}
      .wineryPendingExplain {{ margin-top:6px; font-weight:850; color:#0f172a; }}
      .wineryInvitePendingMeta {{ display:grid; gap:8px; justify-items:end; color:#64748b; font-size:12px; font-weight:900; }}
      .wineryInviteActions {{ display:flex; gap:8px; flex-wrap:wrap; justify-content:flex-end; }}
      .winerySectionHead {{ display:flex; justify-content:space-between; gap:14px; align-items:center; flex-wrap:wrap; }}
      .wineryTotal {{ color:#64748b; font-size:13px; font-weight:900; }}
      .wineryStudioList {{ display:grid; gap:12px; margin-top:12px; }}
      .wineryStudioCard {{ padding:0; overflow:hidden; }}
      .wineryStudioTop {{ display:flex; justify-content:space-between; gap:14px; align-items:flex-start; flex-wrap:wrap; padding:16px; border-bottom:1px solid rgba(2,8,23,.07); }}
      .wineryStudioIdentity {{ display:flex; gap:14px; align-items:center; min-width:0; flex:1; }}
      .wineryStudioAvatar {{ width:54px; height:54px; border-radius:16px; display:flex; align-items:center; justify-content:center; flex:0 0 auto; background:linear-gradient(135deg,rgba(191,245,230,.86),rgba(207,232,255,.82)); color:#0f766e; font-weight:950; border:1px solid rgba(2,8,23,.07); }}
      .wineryStudioEmail {{ margin-top:4px; }}
      .wineryStudioStatus {{ display:grid; gap:6px; justify-items:end; color:#64748b; font-size:12px; font-weight:800; }}
      .wineryStudioBody {{ display:grid; grid-template-columns:280px minmax(0,1fr); gap:14px; padding:16px; }}
      .wineryStudioMeta {{ display:grid; gap:10px; }}
      .wineryPermBox {{ border:1px solid rgba(2,8,23,.07); border-radius:14px; padding:14px; background:rgba(248,250,252,.78); }}
      .wineryBoxTitle {{ font-size:12px; font-weight:950; color:#0f766e; letter-spacing:.07em; text-transform:uppercase; }}
      .wineryPermGrid {{ display:grid; grid-template-columns:repeat(3,minmax(0,1fr)); gap:10px; margin-top:10px; }}
      .wineryPerm {{ border:1px solid rgba(2,8,23,.07); background:#fff; border-radius:12px; padding:12px; min-height:76px; }}
      .wineryPerm b {{ display:block; font-size:13px; font-weight:950; color:#0f172a; }}
      .wineryPerm small {{ display:block; margin-top:4px; font-size:11px; font-weight:900; color:#64748b; line-height:1.35; }}
      .wineryPerm.on {{ border-color:rgba(20,184,166,.18); background:rgba(236,253,245,.78); }}
      .wineryPerm.off {{ opacity:.68; }}
      .wineryControlNote {{ margin-top:12px; color:#475569; font-size:12px; font-weight:850; line-height:1.45; }}
      .wineryStudioActions {{ display:flex; justify-content:space-between; gap:12px; align-items:center; flex-wrap:wrap; padding:16px; border-top:1px solid rgba(2,8,23,.07); }}
      .wineryPresetForm {{ display:flex; gap:8px; flex-wrap:wrap; align-items:end; }}
      .wineryPresetForm label {{ width:100%; margin:0; color:#64748b; font-size:12px; font-weight:950; }}
      .wineryRevokeBtn {{ border-color:rgba(239,68,68,.22); color:#b91c1c; background:rgba(254,242,242,.78); }}
      .wineryEmptyCard {{ margin-top:12px; }}
      @media(max-width:980px) {{ .wineryStudioHero, .wineryStudioBody, .wineryControlGrid, .wineryInviteForm, .wineryTimeline, .wineryFiscalForm {{ grid-template-columns:1fr; }} .wineryFiscalForm .wide {{ grid-column:auto; }} .wineryStudioStatus, .wineryInvitePendingMeta {{ justify-items:start; }} }}
      @media(max-width:620px) {{ .wineryPermGrid {{ grid-template-columns:1fr; }} .wineryPresetForm .btn, .wineryPresetForm select, .wineryStudioActions form, .wineryRevokeBtn, .wineryInviteForm .btn, .wineryHeroActions .btn, .wineryInviteActions .btn {{ width:100%; }} .wineryInvitePending {{ align-items:flex-start; flex-direction:column; }} .wineryInviteActions, .wineryInvitePendingMeta {{ width:100%; justify-items:stretch; justify-content:stretch; }} }}
    </style>
    """


    return HTMLResponse(page(
        title=title,
        subtitle=subtitle,
        body_html=body,
        actions_html=actions,
        msg=msg_arg,
        err=err,
        user_email=user.get("email", ""),
        role=role,
        credits=None,
    ), status_code=status_code)


@router.get("/app/settings/studios")
def studios_settings_redirect(msg: str = ""):
    suffix = f"?msg={msg}" if msg else ""
    return RedirectResponse(f"/app/winery/settings{suffix}", status_code=303)


@router.get("/app/winery/settings", response_class=HTMLResponse)
def winery_settings_page(request: Request, msg: str = "", err: str = ""):
    return _page_impl(request, msg=msg, err=err)


@router.post("/app/winery/settings/fiscal")
def winery_fiscal_settings_save(
    request: Request,
    name: str = Form(""),
    vat: str = Form(""),
    sdi: str = Form(""),
    pec: str = Form(""),
    billing_address: str = Form(""),
    city: str = Form(""),
    billing_cap: str = Form(""),
    province: str = Form(""),
    billing_country: str = Form("IT"),
    csrf_token: str = Form(""),
):
    user = require_any_role(request, ("winery",))
    require_csrf(request, csrf_token)
    values = {
        "name": name, "vat": vat, "sdi": sdi, "pec": pec,
        "billing_address": billing_address, "city": city,
        "billing_cap": billing_cap, "province": province,
        "billing_country": billing_country,
    }
    try:
        profile = normalized_italian_fiscal_profile(values)
    except HTTPException as exc:
        if exc.status_code != 422:
            raise
        errors = _fiscal_errors(values, str(exc.detail))
        err = "Dati non salvati: correggi il campo segnalato." if errors else str(exc.detail)
        return _page_impl(request, err=err, fiscal_values=values, fiscal_errors=errors, status_code=422)
    with pg() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            winery_id = _get_winery_id_for_user(cur, int(user["id"]))
            cur.execute(
                """UPDATE wineries
                   SET name=%s, vat=%s, sdi=%s, pec=%s, billing_address=%s,
                       city=%s, billing_cap=%s, province=%s, billing_country=%s
                   WHERE id=%s""",
                (
                    profile["name"], profile["vat"], profile["sdi"], profile["pec"],
                    profile["billing_address"], profile["city"], profile["billing_cap"],
                    profile["province"], profile["billing_country"], winery_id,
                ),
            )
            conn.commit()
    return RedirectResponse("/app/winery/settings?msg=Profilo%20fiscale%20aggiornato", status_code=303)
