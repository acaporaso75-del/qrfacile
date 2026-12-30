import hashlib
import json
import re
import time
import secrets
from typing import Set
from urllib.parse import quote

from qrfacile_app.pricing_config import credit_cost_for_duration, QR_STANDARD_YEARS, QR_EXTENDED_YEARS
from fastapi import APIRouter, Request, Form, HTTPException
from fastapi.responses import HTMLResponse, RedirectResponse
from psycopg.errors import CheckViolation, UniqueViolation
from psycopg.rows import dict_row

from qrfacile_app.db import pg
from qrfacile_app.export_qr_ui import _admin_active_winery_id, _normalize_email
from qrfacile_app.g5_persona import ADMIN_CHOOSE
from qrfacile_app.gs1 import digital_link, enabled as gs1_enabled
from qrfacile_app.csrf_core import require_csrf_or_same_origin
from qrfacile_app.util import new_slug
from qrfacile_app.auth_core import (
    require_any_role,
    studio_allowed_wineries,
)
from qrfacile_app.ui_shell import page, top_actions, pill, esc, winery_word
from qrfacile_app.guided_flow import render_guided_stepper
from qrfacile_app.services.collaboration_access import require_studio_wine_assignment
from qrfacile_app.services.invitations import (
    assign_wine_invitees,
    lock_qr,
    lock_wine_for_new_label,
    lock_winery_for_invitation,
)

router = APIRouter()

QR_WINES_QR_ITEM_UNIQUE_CONSTRAINT = "uq_qr_wines_qr_item_id"
MAX_VOLUME_ML = 5000
VOLUME_ERROR = f"Scrivi il volume in ml, da 1 a {MAX_VOLUME_ML}."
CHOOSE_LOT = "Scegli il lotto a cui collegare l’etichetta."
CHOOSE_STUDIO = (
    "Scegli lo studio a cui affidare l’etichetta, oppure lascia il lavoro alla cantina. "
    "L’etichetta non è stata creata."
)
CHOOSE_WHO = (
    "Hai scelto uno studio nel menu, ma il lavoro è rimasto alla cantina. "
    "Per affidare l’etichetta allo studio scegli «Affida il lavoro a uno studio grafico collegato»; "
    "altrimenti riporta il menu su «Seleziona studio collegato». L’etichetta non è stata creata."
)
# The menu and the choice above it always say the same thing; without scripts the server asks.
_STUDIO_CHOICE_SCRIPT = """
    <script>
    (function () {
      var menu = document.querySelector('select[name="assigned_studio_user_id"]');
      var choices = document.querySelectorAll('input[name="studio_work_mode"]');
      menu.addEventListener('change', function () {
        choices.forEach(function (choice) {
          if (menu.value !== '0' && choice.value === 'connected') choice.checked = true;
        });
      });
      choices.forEach(function (choice) {
        choice.addEventListener('change', function () {
          if (choice.value !== 'connected') menu.value = '0';
        });
      });
    })();
    </script>
"""
INVITE_EMAIL_ERROR = "Scrivi un’email valida per lo studio da invitare."
LOT_ALREADY_CREATED = (
    "Questo lotto era già stato creato: non abbiamo usato altri QR. "
    "Per farne un altro uguale apri di nuovo la pagina Nuovo lotto."
)


def now() -> int:
    return int(time.time())


def _allowed_winery_ids(user: dict, need: str = "view") -> list[int]:
    role = (user.get("role") or "").lower().strip()

    if role == "admin":
        with pg() as conn:
            with conn.cursor(row_factory=dict_row) as cur:
                cur.execute("SELECT id FROM wineries ORDER BY id")
                return [int(r["id"]) for r in (cur.fetchall() or [])]

    if role == "studio":
        return studio_allowed_wineries(int(user["id"]), need=need)

    # An owner may have more than one winery: all of them, never the first one found.
    with pg() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute("SELECT id FROM wineries WHERE owner_user_id=%s ORDER BY id", (int(user["id"]),))
            return [int(r["id"]) for r in (cur.fetchall() or [])]


def _balances(cur, user_id: int) -> dict:
    cur.execute(
        """
        SELECT credit_type, COALESCE(SUM(delta),0) AS bal
        FROM available_credit_ledger
        WHERE user_id=%s
        GROUP BY credit_type
        """,
        (int(user_id),),
    )

    out = {"wine": 0, "generic": 0}

    for r in (cur.fetchall() or []):
        ct = (r.get("credit_type") or "").strip().lower()
        if ct:
            out[ct] = int(r.get("bal") or 0)

    return out


def _columns(cur, table: str) -> Set[str]:
    cur.execute(
        """
        SELECT column_name
        FROM information_schema.columns
        WHERE table_schema='public' AND table_name=%s
        """,
        (table,),
    )
    return {r["column_name"] for r in (cur.fetchall() or [])}


def _wine(cur, wine_id: int) -> dict:
    cur.execute(
        """
        SELECT qw.id AS wine_id,
               qw.winery_id,
               qw.qr_item_id,
               qw.wine_name,
               qw.vintage,
               qw.lot,
               w.name AS winery_name
        FROM qr_wines qw
        JOIN wineries w ON w.id = qw.winery_id
        WHERE qw.id=%s
        LIMIT 1
        """,
        (int(wine_id),),
    )
    r = cur.fetchone()

    if not r:
        raise HTTPException(404, "Vino non trovato")

    return r


def _winery(cur, winery_id: int) -> dict:
    cur.execute(
        """
        SELECT id AS winery_id, name, owner_user_id
        FROM wineries
        WHERE id=%s
        LIMIT 1
        """,
        (int(winery_id),),
    )
    w = cur.fetchone()

    if not w:
        raise HTTPException(404, "Cantina non trovata")

    return w


def _connected_studios(cur, winery_id: int) -> list[dict]:
    """
    Studi e collaboratori collegati operativamente alla cantina.
    Non c'entra nulla con sconti/bonus commerciali.
    """
    cur.execute(
        """
        SELECT
          sc.studio_user_id,
          sc.can_view,
          sc.can_edit,
          sc.can_create,
          u.email,
          lower(u.role) AS role,
          COALESCE(s.company_name, '') AS company_name
        FROM studio_clients sc /* security-review: selection-only */
        JOIN users u ON u.id = sc.studio_user_id
        LEFT JOIN studios s ON s.user_id = u.id
        WHERE sc.winery_id=%s
          AND lower(u.role) IN ('studio', 'collaborator')
          AND sc.can_view=TRUE
        ORDER BY sc.created_at ASC, sc.studio_user_id ASC
        """,
        (int(winery_id),),
    )
    return cur.fetchall() or []


def _studio_assignment_box(
    *,
    section_no: int,
    studios: list[dict],
    invite_enabled: bool,
    context: str,
    invite_email: str = "",
    email_error: bool = False,
    assigned_id: int = 0,
    studio_error: bool = False,
    unclear: bool = False,
) -> str:
    """With an error the box opens on the choice to correct, with what was written."""
    # Without connected studios that choice is off: propose the one that can be sent.
    connected_checked = " checked" if studio_error and studios else ""
    self_checked = "" if email_error or connected_checked else " checked"
    opts = ["<option value='0'>Seleziona studio collegato</option>"]
    for st in studios:
        sid = int(st["studio_user_id"])
        name = ((st.get("company_name") or "").strip() or (st.get("email") or "Studio"))
        selected = " selected" if sid == assigned_id else ""
        opts.append(f"<option value='{sid}'{selected}>{esc(name)}</option>")

    connected_disabled = "" if studios else "disabled"
    invite_html = """
      <div class="note">
        Vuoi invitare uno studio nuovo? Chiedi alla cantina: l’invito lo manda la cantina dal suo Centro inviti.
      </div>
    """
    if invite_enabled:
        invite_html = f"""
          <label class="newWineWorkOption">
            <input type="radio" name="studio_work_mode" value="invite"{" checked" if email_error else ""}>
            <span>
              <b>Invita nuovo Studio Grafico</b>
              <small>Prepariamo un invito per questa etichetta. Lo trovi nel Centro inviti: da qui non parte nessuna email.
              Dal Centro inviti puoi invitare anche un collaboratore.</small>
            </span>
          </label>
          <div class="newWineWorkNested">
            <label for="f-invite_studio_email">Email Studio Grafico</label>
            <input id="f-invite_studio_email" class="input" name="invite_studio_email" type="email" placeholder="studio@example.com"
              value="{esc(invite_email)}"{' aria-invalid="true"' if email_error else ""}>
          </div>
        """

    # Most wineries work alone: keep the studio options folded away.
    details = '<details class="newWineStudioDetails">'
    if email_error or studio_error or unclear:
        details = details.replace(">", " open>")
    return f"""
    {details}
    <summary class="newWineSectionTitle" style="margin-top:24px;cursor:pointer">
      <span>{int(section_no)}</span>
      <div>
        <b>Lavori con uno studio grafico? (facoltativo)</b>
        <small>Se fai tutto tu, salta questo passaggio. {esc(context)}</small>
      </div>
    </summary>

    <div class="newWineWorkBox">
      <label class="newWineWorkOption">
        <input type="radio" name="studio_work_mode" value="self"{self_checked}>
        <span>
          <b>La cantina gestisce direttamente il lavoro</b>
          <small>Solo gli utenti autorizzati della cantina potranno modificare e pubblicare.</small>
        </span>
      </label>

      <label class="newWineWorkOption">
        <input type="radio" name="studio_work_mode" value="connected" {connected_disabled}{connected_checked}>
        <span>
          <b>Affida il lavoro a uno studio grafico collegato</b>
          <small>Lo studio potrà modificare l’etichetta; la pubblicazione resta sotto il controllo della cantina.</small>
        </span>
      </label>
      <div class="newWineWorkNested">
        <label for="f-assigned_studio_user_id">Studio collegato</label>
        <select id="f-assigned_studio_user_id" name="assigned_studio_user_id" {connected_disabled}{' aria-invalid="true"' if studio_error or unclear else ""}>
          {''.join(opts)}
        </select>
        <div class="note" style="margin-top:10px">
          Scegli lo studio che preparerà questa etichetta. Potrai cambiare assegnazione dalla dashboard.
        </div>
      </div>

      {invite_html}
    </div>
    </details>
    {_STUDIO_CHOICE_SCRIPT}
    """


def _invite_email(value: str) -> str:
    """The address as the invitation keeps it, or an empty string when nobody could receive it."""
    email = "".join((value or "").split()).lower()
    return email if _normalize_email(email) else ""


def _create_studio_invite_for_context(
    cur,
    *,
    winery_id: int,
    inviter_user_id: int,
    studio_email: str,
    wine_id: int | None = None,
    label_id: int | None = None,
) -> None:
    studio_email = _invite_email(studio_email)
    if not studio_email:
        # The pages check it before creating anything: never go on without the invitation.
        raise HTTPException(422, INVITE_EMAIL_ERROR)

    # Already held by a new label; a new lot holds nothing that others wait for.
    lock_winery_for_invitation(cur, int(winery_id))
    token = secrets.token_urlsafe(32)
    invite_type = "label" if label_id else ("wine" if wine_id else "studio")
    cur.execute(
        """INSERT INTO invites(legacy_token,token_hash,invite_type,inviter_user_id,inviter_role,
             invitee_email,target_role,winery_id,wine_id,label_id,permissions_json,status,expires_at,created_at,send_attempts)
           VALUES(NULL,%s,%s,%s,'winery',%s,'studio',%s,%s,%s,%s::jsonb,'pending',now()+interval '14 days',now(),0)""",
        (hashlib.sha256(token.encode()).hexdigest(),invite_type,int(inviter_user_id),studio_email,
         int(winery_id),int(wine_id) if wine_id else None,int(label_id) if label_id else None,
         json.dumps({"can_view":True,"can_edit":True,"can_create":False,"can_publish":False})),
    )


def _assign_connected_studio_to_label(cur, label_id: int, winery_id: int, studio_user_id: int) -> bool:
    """
    Assegna uno studio o un collaboratore collegato a una etichetta specifica.

    Regola:
    - lo studio resta studio;
    - la cantina resta proprietaria;
    - lo studio può lavorare operativamente;
    - la pubblicazione resta sempre cantina/admin.

    Il collegamento letto qui è già fermo fino al commit: _lock_label_creation per chi crea,
    _hold_chosen_studio per lo studio scelto.
    """
    cur.execute(
        """
        SELECT sc.studio_user_id, sc.can_view, sc.can_edit, sc.can_create
        FROM studio_clients sc
        JOIN users u ON u.id = sc.studio_user_id
        WHERE sc.winery_id=%s
          AND sc.studio_user_id=%s
          AND lower(u.role) IN ('studio', 'collaborator')
        LIMIT 1
        """,
        (int(winery_id), int(studio_user_id)),
    )
    sc = cur.fetchone()

    if not sc or not bool(sc.get("can_view")):
        return False

    can_view = True
    can_edit = bool(sc.get("can_edit"))
    can_media = bool(sc.get("can_edit"))
    can_export = bool(sc.get("can_edit") or sc.get("can_create"))
    can_publish = False

    cur.execute(
        """
        INSERT INTO label_collaborators
          (wine_label_id, collaborator_user_id, role,
           can_view, can_edit, can_media, can_export, can_publish,
           commission_rate, active, created_at, updated_at)
        VALUES
          (%s,%s,'studio',%s,%s,%s,%s,%s,0.0,TRUE,now(),now())
        ON CONFLICT (wine_label_id, collaborator_user_id)
        WHERE active=TRUE
        DO UPDATE SET
          role='studio',
          can_view=EXCLUDED.can_view,
          can_edit=EXCLUDED.can_edit,
          can_media=EXCLUDED.can_media,
          can_export=EXCLUDED.can_export,
          can_publish=EXCLUDED.can_publish,
          commission_rate=EXCLUDED.commission_rate,
          updated_at=now()
        """,
        (
            int(label_id),
            int(studio_user_id),
            can_view,
            can_edit,
            can_media,
            can_export,
            can_publish,
        ),
    )
    return True


# ============================================================
# NEW LOT - Nuovo lotto vino
# ============================================================

@router.get("/app/new-wine", response_class=HTMLResponse)
def new_wine_get(
    request: Request,
    winery_id: int = 0,
    wine_master_id: int = 0,
    msg: str = "",
    err: str = "",
):
    user = require_any_role(request, ("winery", "studio", "admin"), winery_id=winery_id or None, need="view")
    return _new_lot_page(request, user, winery_id, wine_master_id, msg=msg, err=err)


def _new_lot_page(
    request: Request,
    user: dict,
    winery_id: int,
    wine_master_id: int = 0,
    *,
    msg: str = "",
    err: str = "",
    values: dict | None = None,
    status_code: int = 200,
) -> HTMLResponse:
    """The new lot form. `values` puts back what was written after an error."""
    values = values or {}
    creation_key = values.get("creation_key") or secrets.token_urlsafe(24)
    duration = int(values.get("qr_duration_years") or QR_STANDARD_YEARS)

    role = (user.get("role") or "").lower().strip()
    uid = int(user["id"])

    allowed_view = _allowed_winery_ids(user, need="view")

    if role == "winery" and len(allowed_view) == 1:
        owner_winery_id = int(allowed_view[0])
        if winery_id and int(winery_id) != owner_winery_id:
            raise HTTPException(403, "Forbidden")
        winery_id = owner_winery_id

    if not allowed_view:
        return HTMLResponse(page(
            title="QRFACILE · Nuovo lotto",
            subtitle="Nuovo lotto",
            body_html="""
            <section class="newWineWrap">
              <div class="card">
                <div class="h2">Nessuna cantina disponibile</div>
                <div class="p">Non risultano cantine collegate a questo account.</div>
              </div>
            </section>
            """,
            role=role,
            user_email=user.get("email", ""),
            credits={"wine": 0, "generic": 0},
        ), status_code=200)

    selected_winery = None
    wine_masters = []
    trade_formats = []
    balances = {"wine": 0, "generic": 0}
    # The lot always uses the QR of the winery, also when a studio creates it.
    # A studio sees that number only where it is allowed to use it.
    payer_balance = None
    allowed_create = _allowed_winery_ids(user, need="create")
    can_create = role != "studio" or int(winery_id or 0) in allowed_create
    new_master_href = "/app/new-wine-master"

    with pg() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            balances = _balances(cur, uid)

            if winery_id:
                if int(winery_id) not in allowed_view:
                    raise HTTPException(403, "Forbidden")

                selected_winery = _winery(cur, int(winery_id))
                # The new wine must stay in this winery when that page would propose another one, or none.
                if (_admin_active_winery_id(cur, uid) != int(winery_id) if role == "admin"
                        else can_create and len(allowed_create) > 1):
                    new_master_href += f"?winery_id={int(winery_id)}"
                if can_create:
                    payer_balance = _balances(cur, int(selected_winery["owner_user_id"]))["wine"]

                try:
                    # Without permission to create, the wines of the winery are not shown.
                    cur.execute(
                        """
                        SELECT id, name
                        FROM wines_master
                        WHERE winery_id=%s AND %s
                        ORDER BY lower(name)
                        LIMIT 800
                        """,
                        (int(winery_id), can_create),
                    )
                    wine_masters = cur.fetchall() or []
                except Exception:
                    wine_masters = []

                if can_create and gs1_enabled(request):
                    cur.execute('''
                        SELECT f.id, f.wine_master_id, f.volume_ml, f.gtin, m.name
                        FROM wine_trade_formats f JOIN wines_master m ON m.id=f.wine_master_id
                        WHERE m.winery_id=%s ORDER BY m.name, f.volume_ml
                    ''', (int(winery_id),))
                    trade_formats = cur.fetchall()

            cur.execute(
                """
                SELECT id AS winery_id, name
                FROM wineries
                WHERE id = ANY(%s)
                ORDER BY lower(name)
                """,
                (allowed_view,),
            )
            wineries = cur.fetchall() or []

    opts = []
    sel_wid = int(selected_winery["winery_id"]) if selected_winery else 0

    if not sel_wid:
        opts.append("<option value='' selected>— Seleziona cantina —</option>")

    for w in wineries:
        wid = int(w["winery_id"])
        selected = "selected" if sel_wid and wid == sel_wid else ""
        opts.append(
            f"<option value='{wid}' {selected}>{esc(w.get('name') or '')}</option>"
        )

    selected_master_id = int(wine_master_id or 0)
    master_ids = {int(wm["id"]) for wm in (wine_masters or [])}
    if not selected_master_id and len(master_ids) == 1:
        # A winery with a single wine should not have to pick it from a list.
        selected_master_id = next(iter(master_ids))
    keep_master_selection = selected_master_id in master_ids
    format_picker = ""
    if gs1_enabled(request) and sel_wid:
        format_options = "".join(
            f'<option value="{f["id"]}" data-master="{f["wine_master_id"]}" data-volume="{f["volume_ml"]}"'
            f'{" selected" if int(f["id"]) == values.get("trade_format_id") else ""}>'
            f'{esc(f["name"])} · {f["volume_ml"]} ml{(" · " + esc(f["gtin"])) if f["gtin"] else ""}</option>'
            for f in trade_formats
        )
        format_picker = f"""
          <div>
            <label for="wine-format">Formato salvato</label>
            <select id="wine-format" name="trade_format_id"><option value="0">Inserimento manuale</option>{format_options}</select>
            <p><a href="/app/wine-formats?winery_id={sel_wid}&amp;wine_master_id={selected_master_id}">Gestisci formati ed EAN</a></p>
          </div>
        """
    # An EAN needs the lot code to build its link: without formats the code is always optional.
    lot_optional = "È facoltativo, ma serve se scegli un formato con codice EAN." if format_picker else "È facoltativo."
    master_placeholder_selected = "" if keep_master_selection else "selected"
    master_opts = [f"<option value='0' {master_placeholder_selected}>— Scegli il vino —</option>"]

    for wm in (wine_masters or []):
        mid = int(wm["id"])
        selected = "selected" if keep_master_selection and selected_master_id == mid else ""
        master_opts.append(
            f"<option value='{mid}' {selected}>{esc(wm.get('name') or '')}</option>"
        )

    if role == "winery" and selected_winery and len(allowed_view) == 1:
        winery_field_html = f"""
            <div class="readonlyField">
              <div class="readonlyLabel">Cantina</div>
              <div class="readonlyValue">{esc(selected_winery.get('name') or '')}</div>
              <input type="hidden" name="winery_id" value="{sel_wid}">
            </div>
            <div class="note" style="margin-top:10px">
              La cantina è collegata automaticamente al tuo account.
            </div>
        """
    else:
        winery_field_html = f"""
            <label for="f-winery_id">Cantina</label>
            <select id="f-winery_id" name="winery_id" required onchange="newWineReloadForWinery(this)">
              {''.join(opts)}
            </select>
            <div class="note" style="margin-top:10px">
              Se non hai il permesso di creare, il salvataggio verrà bloccato.
            </div>
        """

    subtitle = "Crea nuovo lotto vino"
    winery_hint = "Seleziona la cantina, scegli il vino e compila i dati principali del lotto."

    if selected_winery:
        subtitle = f"Nuovo lotto per {esc(selected_winery.get('name') or '')}"
        winery_hint = "La cantina è già selezionata. Scegli il vino a cui collegare il lotto."

    whose_credits = "tuoi QR vino" if role == "winery" else "QR vino della cantina"
    balance_title = "QR vino disponibili" if role == "winery" else "QR vino della cantina"
    balance_pill = "" if payer_balance is None else pill(f"{balance_title}: {payer_balance}", "green") + " "
    balance_value = "" if payer_balance is None else f'''
          <div class="newWineHeroCardTitle">{balance_title}</div>
          <div class="newWineCreditValue">{payer_balance}</div>'''

    actions = (
        balance_pill +
        top_actions(
            ("/app/start", "Menu"),
            ("/app/dashboard", "Dashboard"),
            (new_master_href, "Nuovo vino"),
            ("/app/billing", "Acquisti"),
            ("/logout", "Esci"),
        )
    )

    msg_html = ""
    if msg:
        msg_html = f"""
        <div class="note note-ok" role="status" style="margin-top:18px">
          <b>OK:</b> {esc(msg)}
        </div>
        """

    has_master_options = bool(wine_masters)
    no_master_html = ""
    create_disabled = ""
    if selected_winery and not can_create:
        create_disabled = "disabled"
        no_master_html = """
        <div class="note" style="margin-top:16px">
          Per creare un lotto chiedi alla cantina il permesso di creare.
        </div>
        """
    elif selected_winery and not has_master_options:
        create_disabled = "disabled"
        no_master_html = f"""
        <div class="note" style="margin-top:16px">
          Prima di creare un lotto devi aggiungere almeno un <b>vino</b>.
          Il lotto verrà collegato al vino scelto e avrà il suo QR definitivo.
          <div style="margin-top:12px">
            <a class="btn btn-primary" href="{new_master_href}">Crea il vino</a>
          </div>
        </div>
        """

    studio_note_html = ""
    if role == "winery":
        studio_note_html = """
        <div class="note" style="margin-top:16px">
          Lavori con uno studio grafico? Potrai invitarlo dopo, dalle
          <a class="dashboardInlineLink" href="/app/winery/settings">impostazioni della cantina</a>.
        </div>
        """

    duration_options = "".join(
        f'<option value="{years}" data-cost="{credit_cost_for_duration(years)}"'
        f'{" selected" if years == duration else ""}>'
        f'{years} anni · usa {credit_cost_for_duration(years)} QR vino</option>'
        for years in (QR_STANDARD_YEARS, QR_EXTENDED_YEARS)
    )
    volume_invalid = ' aria-invalid="true"' if err == VOLUME_ERROR else ""

    body = f"""
    <section class="newWineWrap">
      <div class="newWineHero">
        <div>
          <div class="newWineEyebrow">Lotti QR</div>
          <h1 class="h1" style="margin:0">{subtitle}</h1>
          <div class="p">
            Il lotto è la singola produzione del vino (annata e codice lotto).
            Creandolo ottieni subito il QR definitivo: usa <b>1 dei {whose_credits}</b>
            (2 se scegli la durata di 25 anni).
          </div>
          {msg_html}
        </div>

        <div class="newWineHeroCard">
          {balance_value}
          <div class="newWineHeroCardText">Questo lotto usa 1 QR vino (2 per la durata di 25 anni)</div>
        </div>
      </div>

      {render_guided_stepper(0, "wine")}

      <form class="card newWineForm" method="post" action="/app/new-wine" id="new-lot-form">
        <input type="hidden" name="creation_key" value="{esc(creation_key)}" autocomplete="off">
        <div class="newWineSectionTitle">
          <span>1</span>
          <div>
            <b>Cantina e vino</b>
            <small>{winery_hint}</small>
          </div>
        </div>

        <div class="newWineGrid2">
          <div>
            {winery_field_html}
          </div>

          <div>
            <label for="wine-master-id">Vino</label>
            <select id="wine-master-id" name="wine_master_id">
              {''.join(master_opts)}
            </select>
            <div class="note" style="margin-top:10px">
              Dal vino scelto il lotto prende solo il nome: gli altri dati li aggiungi tu. Il vino non è nell’elenco?
              <a class="dashboardInlineLink" href="{new_master_href}">Aggiungilo qui</a>.
            </div>
          </div>
        </div>

        <div class="newWineSectionTitle" style="margin-top:24px">
          <span>2</span>
          <div>
            <b>Dati lotto</b>
            <small>Compila i dati principali. Potrai completare i dati obbligatori e le immagini dopo la creazione.</small>
          </div>
        </div>

        <div class="newWineGrid3">
          <input type="hidden" name="wine_name">
          {format_picker}

          <div>
            <label for="f-vintage">Annata (se dichiarata in etichetta)</label>
            <input id="f-vintage" class="input" name="vintage" value="{esc(values.get("vintage") or "")}" placeholder="2023">
          </div>

          <div>
            <label for="f-lot">Codice lotto</label>
            <input id="f-lot" class="input" name="lot" value="{esc(values.get("lot") or "")}" placeholder="L001/7" aria-describedby="new-lot-hint">
            <div class="note" id="new-lot-hint" style="margin-top:10px">
              Lo trovi stampato sulla bottiglia o sul cartone, spesso dopo la lettera L.
              {lot_optional}
            </div>
          </div>

          <div>
            <label for="wine-volume-ml">Volume in ml</label>
            <input class="input" id="wine-volume-ml" name="volume_ml" value="{esc(values.get("volume_ml", "750"))}" inputmode="numeric" required{volume_invalid}>
          </div>

          <div>
            <label for="f-alcohol">Grado alcolico (% vol)</label>
            <input id="f-alcohol" class="input" name="alcohol" value="{esc(values.get("alcohol") or "")}" placeholder="13.5">
          </div>

          <div>
            <label for="wine-qr-duration">Durata QR vino</label>
            <select id="wine-qr-duration" name="qr_duration_years">
              {duration_options}
            </select>
            <div class="note" style="margin-top:10px">
              Puoi creare un QR standard da 10 anni oppure un QR esteso da 25 anni.
            </div>
          </div>
        </div>

        {no_master_html}
        {studio_note_html}

        <div class="newWineActions">
          <button class="btn btn-primary" type="submit" id="new-lot-submit" {create_disabled}>Crea il lotto (usa {credit_cost_for_duration(duration)} QR)</button>
          <a class="btn" href="/app/dashboard">Torna alla dashboard</a>
        </div>

        <div class="note" style="margin-top:16px">
          Dopo la creazione si apre il passo successivo: ingredienti e allergeni.
          Poi aggiungerai le immagini e scaricherai il QR per la stampa.
        </div>
      </form>

      <style>
        .newWineWrap {{
          max-width:1180px;
          margin:0 auto;
        }}

        .newWineHero {{
          border:1px solid rgba(2,8,23,.08);
          border-radius:28px;
          overflow:hidden;
          box-shadow:0 24px 80px rgba(2,8,23,.08);
          background:
            radial-gradient(circle at 8% 12%, rgba(191,245,230,.58), transparent 34%),
            radial-gradient(circle at 92% 8%, rgba(207,232,255,.58), transparent 34%),
            linear-gradient(135deg,rgba(255,255,255,.96),rgba(248,252,250,.92));
          padding:30px;
          display:grid;
          grid-template-columns:minmax(0,1.4fr) 260px;
          gap:24px;
          align-items:end;
        }}

        .newWineEyebrow {{
          display:inline-flex;
          padding:7px 12px;
          border-radius:999px;
          background:rgba(20,184,166,.10);
          color:#0f766e;
          font-size:12px;
          font-weight:950;
          letter-spacing:.08em;
          text-transform:uppercase;
        }}

        .newWineHeroCard {{
          border:1px solid rgba(2,8,23,.08);
          background:rgba(255,255,255,.72);
          border-radius:24px;
          padding:18px;
          box-shadow:0 18px 45px rgba(2,8,23,.06);
        }}

        .newWineHeroCardTitle {{
          color:#64748b;
          font-size:12px;
          font-weight:950;
          letter-spacing:.08em;
          text-transform:uppercase;
        }}

        .newWineCreditValue {{
          margin-top:10px;
          font-size:46px;
          line-height:1;
          font-weight:950;
        }}

        .newWineHeroCardText {{
          margin-top:8px;
          color:#64748b;
          font-size:13px;
          font-weight:800;
          line-height:1.35;
        }}

        .newWineForm {{
          margin-top:18px;
          padding:26px;
        }}

        .readonlyField {{
          border:1px solid rgba(2,8,23,.10);
          border-radius:14px;
          background:rgba(248,250,252,.92);
          padding:13px 14px;
          min-height:48px;
        }}

        .readonlyLabel {{
          color:#64748b;
          font-size:12px;
          font-weight:900;
          line-height:1.2;
        }}

        .readonlyValue {{
          margin-top:4px;
          color:#0f172a;
          font-weight:950;
          line-height:1.25;
        }}

        .newWineSectionTitle {{
          display:flex;
          gap:12px;
          align-items:flex-start;
          margin-bottom:14px;
        }}

        .newWineSectionTitle span {{
          width:34px;
          height:34px;
          border-radius:13px;
          display:flex;
          align-items:center;
          justify-content:center;
          background:linear-gradient(135deg,rgba(191,245,230,.92),rgba(207,232,255,.92));
          font-weight:950;
          flex:0 0 auto;
        }}

        .newWineSectionTitle b {{
          display:block;
          font-size:17px;
          font-weight:950;
        }}

        .newWineSectionTitle small {{
          display:block;
          margin-top:3px;
          color:#64748b;
          font-weight:750;
          line-height:1.35;
        }}

        .newWineGrid2 {{
          display:grid;
          grid-template-columns:1fr 1fr;
          gap:16px;
        }}

        .newWineGrid3 {{
          display:grid;
          grid-template-columns:1fr 1fr 1fr;
          gap:16px;
        }}

        .newWineActions {{
          margin-top:22px;
          display:flex;
          gap:12px;
          flex-wrap:wrap;
        }}

        .newWineWorkBox {{
          border:1px solid rgba(2,8,23,.08);
          border-radius:18px;
          background:rgba(248,250,252,.72);
          padding:16px;
          display:grid;
          gap:12px;
        }}

        .newWineWorkOption {{
          display:flex;
          gap:12px;
          align-items:flex-start;
          border:1px solid rgba(2,8,23,.08);
          border-radius:14px;
          background:white;
          padding:13px 14px;
          cursor:pointer;
        }}

        .newWineWorkOption input {{
          margin-top:4px;
        }}

        .newWineWorkOption b,
        .newWineWorkOption small {{
          display:block;
        }}

        .newWineWorkOption small {{
          margin-top:3px;
          color:#64748b;
          line-height:1.35;
        }}

        .newWineWorkNested {{
          padding:0 4px 4px 30px;
        }}

        .dashboardInlineLink {{
          display:inline-flex;
          padding:5px 8px;
          border-radius:999px;
          background:rgba(236,253,245,.70);
          border:1px solid rgba(20,184,166,.12);
          font-size:12px;
          font-weight:900;
          color:#0f766e;
        }}

        @media(max-width:950px) {{
          .newWineHero {{
            grid-template-columns:1fr;
          }}

          .newWineGrid2,
          .newWineGrid3 {{
            grid-template-columns:1fr;
          }}
        }}

        @media(max-width:560px) {{
          .newWineHero,
          .newWineForm {{
            padding:22px;
          }}

          .newWineActions .btn {{
            width:100%;
          }}
        }}
      </style>

      <script>
        const tradeFormat = document.getElementById("wine-format");
        if (tradeFormat) {{
          const master = document.getElementById("wine-master-id");
          const volume = document.getElementById("wine-volume-ml");
          function syncFormat() {{
            for (const option of tradeFormat.options) {{
              option.disabled = option.hidden = Boolean(option.dataset.master && option.dataset.master !== master.value);
            }}
            if (tradeFormat.selectedOptions[0]?.disabled) tradeFormat.value = "0";
            const selectedVolume = tradeFormat.selectedOptions[0]?.dataset.volume;
            volume.readOnly = Boolean(selectedVolume);
            if (selectedVolume) volume.value = selectedVolume;
          }}
          master.addEventListener("change", syncFormat);
          tradeFormat.addEventListener("change", syncFormat);
          syncFormat();
        }}
        (function () {{
          // Only a help for the user: the server refuses the double lot by itself.
          const form = document.getElementById("new-lot-form");
          const button = document.getElementById("new-lot-submit");
          const years = document.getElementById("wine-qr-duration");
          const blocked = button.disabled;
          let sending = false;
          function ready() {{
            sending = false;
            button.disabled = blocked;
            button.textContent = "Crea il lotto (usa " + years.selectedOptions[0].dataset.cost + " QR)";
          }}
          years.addEventListener("change", function () {{ if (!sending) ready(); }});
          form.addEventListener("submit", function (event) {{
            if (sending) {{ event.preventDefault(); return; }}
            sending = true;
            button.disabled = true;
            button.textContent = "Creazione in corso…";
            window.setTimeout(ready, 20000);
          }});
          window.addEventListener("pageshow", ready);
        }})();
        function newWineReloadForWinery(selectEl) {{
          var wineryId = selectEl && selectEl.value ? selectEl.value : "0";
          if (!wineryId || wineryId === "0") return;

          var url = new URL("/app/new-wine", window.location.origin);
          url.searchParams.set("winery_id", wineryId);

          var form = selectEl.form;
          if (form) {{
            var master = form.querySelector('select[name="wine_master_id"]');
            if (master && master.value && master.value !== "0") {{
              url.searchParams.set("wine_master_id", master.value);
            }}
          }}

          window.location.href = url.toString();
        }}
      </script>
    </section>
    """

    return HTMLResponse(page(
        title="QRFACILE · Nuovo lotto",
        subtitle="Nuovo lotto",
        body_html=body,
        actions_html=actions,
        msg="",
        err=err,
        user_email=user.get("email", ""),
        role=role,
        credits=balances,
    ), status_code=status_code)


def _subscription_gate_for_new_wine(cur, user: dict, owner_user_id: int, winery_id: int) -> tuple[bool, str]:
    """
    Regola:
    - admin: può creare sempre.
    - se non esiste subscription active: non blocca qui; decide il saldo crediti.
      Questo permette l'uso dei 3 crediti QR vino gratuiti iniziali.
    - subscription legacy scaduta: i crediti ancora disponibili consentono nuovi QR.
    - se subscription active valida: ok.
    """
    role = (user.get("role") or "").lower().strip()

    if role == "admin":
        return True, ""

    cur.execute(
        """
        SELECT plan, expires_at
        FROM subscriptions
        WHERE user_id=%s
          AND COALESCE(winery_id, 0)=COALESCE(%s, 0)
          AND status='active'
        ORDER BY expires_at DESC
        LIMIT 1
        """,
        (int(owner_user_id), int(winery_id) if winery_id else None),
    )
    sub = cur.fetchone()

    if not sub:
        return True, ""

    expires_at = int(sub.get("expires_at") or 0)

    if expires_at and expires_at < now():
        # New annual allowances and perpetual credits survive a legacy subscription.
        cur.execute("SELECT COALESCE(SUM(delta),0) AS balance FROM available_credit_ledger WHERE user_id=%s AND credit_type='wine'", (int(owner_user_id),))
        if int((cur.fetchone() or {}).get('balance') or 0) <= 0:
            return False, "Unità esaurite o scadute: acquista un pacchetto per creare nuovi QR vino."

    return True, ""



def _insufficient_wine_credits() -> RedirectResponse:
    return RedirectResponse(
        url="/app/billing?err=QR%20vino%20insufficienti%3A%20acquista%20un%20pacchetto",
        status_code=303,
    )


def _claim_lot_creation(cur, winery_id: int, creation: str) -> int | None:
    """Serialize equal submissions of one form; return the lot already created.

    The lock lasts until commit or rollback, so a second identical request waits
    for the first one and then reads its committed result. The mark lives in
    qr_items.payload: no extra table or column is needed.
    """
    cur.execute(
        "SELECT pg_advisory_xact_lock(hashtextextended('qrf:new-lot:' || %s::text, 0))",
        (creation,),
    )
    cur.execute(
        """
        SELECT qw.id
        FROM qr_items qi
        JOIN qr_wines qw ON qw.qr_item_id = qi.id
        WHERE qi.winery_id=%s AND qi.payload->>'creation'=%s
        ORDER BY qw.id
        LIMIT 1
        """,
        (int(winery_id), creation),
    )
    row = cur.fetchone()
    return int(row["id"]) if row else None


@router.post("/app/new-wine")
def new_wine_post(
    request: Request,
    winery_id: int = Form(...),
    wine_master_id: int = Form(0),
    wine_name: str = Form(""),
    vintage: str = Form(""),
    lot: str = Form(""),
    volume_ml: str = Form(""),
    alcohol: str = Form(""),
    qr_duration_years: int = Form(QR_STANDARD_YEARS),
    studio_work_mode: str = Form("self"),
    invite_studio_email: str = Form(""),
    trade_format_id: int = Form(0),
    creation_key: str = Form(""),
):
    require_csrf_or_same_origin(request)
    user = require_any_role(request, ("winery", "studio", "admin"))

    require_any_role(
        request,
        ("winery", "studio", "admin"),
        winery_id=int(winery_id),
        need="create",
    )

    invite_studio = str(studio_work_mode or "").strip().lower() == "invite"
    if invite_studio and (user.get("role") or "").lower().strip() != "winery":
        raise HTTPException(403, "Solo la cantina può invitare uno studio.")

    wine_master_id = int(wine_master_id or 0)

    vintage = (vintage or "").strip()[:20] or None
    lot = (lot or "").strip()[:60] or None
    alcohol = (alcohol or "").strip()[:20] or None

    try:
        duration_years = int(qr_duration_years or QR_STANDARD_YEARS)
    except Exception:
        duration_years = QR_STANDARD_YEARS

    if duration_years not in (QR_STANDARD_YEARS, QR_EXTENDED_YEARS):
        duration_years = QR_STANDARD_YEARS

    credit_cost = credit_cost_for_duration(duration_years)

    # Direct Python callers may leave the form defaults in place.
    format_id = trade_format_id if type(trade_format_id) is int else 0
    creation_key = creation_key if isinstance(creation_key, str) else ""

    def form_again(message: str, status_code: int = 422) -> HTMLResponse:
        return _new_lot_page(
            request, user, int(winery_id), wine_master_id, err=message, status_code=status_code,
            values={
                "creation_key": creation_key, "vintage": vintage, "lot": lot, "volume_ml": volume_ml,
                "alcohol": alcohol, "qr_duration_years": duration_years, "trade_format_id": format_id,
            },
        )

    def no_credits(balance: int = 0):
        if (user.get("role") or "").lower().strip() == "winery":
            return _insufficient_wine_credits()
        # The lot uses the QR of the winery: the studio cannot buy them for itself.
        missing = "abbastanza QR vino" if balance > 0 else "QR vino disponibili"
        return form_again(f"La cantina non ha {missing}: chiedile di acquistarne.", 409)

    if creation_key and not re.fullmatch(r"[A-Za-z0-9_-]{20,80}", creation_key):
        creation_key = ""
        return form_again("La pagina non era più valida. Controlla i dati e riprova.")

    volume_text = str(volume_ml or "").strip()
    vol = int(volume_text) if re.fullmatch(r"[0-9]{1,6}", volume_text) else 0
    if not format_id and not 1 <= vol <= MAX_VOLUME_ML:
        return form_again(VOLUME_ERROR)
    if invite_studio and not _invite_email(invite_studio_email):
        return form_again(f"{INVITE_EMAIL_ERROR} Il lotto non è stato creato.")

    # Same form and same data = same request sent twice. A page opened again has
    # another key, so two equal lots made on purpose stay two lots.
    creation = ""
    if creation_key:
        creation = hashlib.sha256(json.dumps([
            creation_key, int(winery_id), wine_master_id, format_id, vol, vintage, lot, alcohol, duration_years,
        ]).encode()).hexdigest()

    ts = now()
    from qrfacile_app.annual_packages import anniversary
    expires_at = anniversary(ts, duration_years)

    with pg() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            w = _winery(cur, int(winery_id))
            owner_user_id = int(w["owner_user_id"])

            if creation:
                existing_id = _claim_lot_creation(cur, int(winery_id), creation)
                if existing_id:
                    conn.rollback()
                    return RedirectResponse(
                        f"/app/wine/{existing_id}/compliance?msg={quote(LOT_ALREADY_CREATED)}#ingredienti",
                        status_code=303,
                    )

            if (user.get("role") or "").lower().strip() == "studio" and not _lock_studio_link(
                    cur, int(winery_id), int(user["id"])):
                raise HTTPException(403, "Forbidden")

            if wine_master_id > 0:
                cur.execute(
                    """
                    SELECT id, name
                    FROM wines_master
                    WHERE id=%s AND winery_id=%s
                    LIMIT 1
                    """,
                    (wine_master_id, int(winery_id)),
                )
                wm = cur.fetchone()

                if not wm:
                    raise HTTPException(404, "Vino non disponibile")

                wine_name_final = (wm.get("name") or "").strip()
                wine_master_id = int(wm["id"])

            else:
                conn.rollback()
                return form_again("Scegli prima il vino.")

            gs1_code = None
            if format_id:
                if not gs1_enabled(request):
                    raise HTTPException(422, "Formato non disponibile")
                cur.execute('''
                    SELECT volume_ml, gtin FROM wine_trade_formats
                    WHERE id=%s AND wine_master_id=%s FOR SHARE
                ''', (format_id, wine_master_id))
                trade_format = cur.fetchone()
                if not trade_format:
                    raise HTTPException(422, "Il formato non appartiene al vino selezionato.")
                vol = trade_format["volume_ml"]
                gs1_code = trade_format["gtin"]
                if gs1_code:
                    try:
                        digital_link("https://qrfacile.it", gs1_code, lot)
                    except ValueError as exc:
                        raise HTTPException(422, str(exc)) from exc

            sub_ok, _ = _subscription_gate_for_new_wine(
                cur,
                user,
                owner_user_id,
                int(winery_id),
            )

            if not sub_ok:
                conn.rollback()
                return no_credits()

            cur.execute(
                """
                SELECT COALESCE(SUM(delta), 0) AS balance
                FROM available_credit_ledger
                WHERE user_id=%s AND credit_type='wine'
                """,
                (owner_user_id,),
            )
            balance_wine = int((cur.fetchone() or {}).get("balance") or 0)

            if balance_wine < credit_cost:
                conn.rollback()
                return no_credits(balance_wine)

            slug = new_slug()
            public_path = f"/e/{slug}"

            cur.execute(
                """
                INSERT INTO qr_items(
                  owner_user_id, winery_id, qr_type, status, slug, title,
                  has_back, public_path, payload, created_at, updated_at
                )
                VALUES (%s,%s,'cantina','bozza',%s,%s,1,%s,%s::jsonb,%s,%s)
                RETURNING id
                """,
                (
                    owner_user_id,
                    int(winery_id),
                    slug,
                    wine_name_final,
                    public_path,
                    json.dumps({"creation": creation} if creation else {}),
                    ts,
                    ts,
                ),
            )
            qr_item_id = int(cur.fetchone()["id"])

            cols = _columns(cur, "qr_wines")
            base_cols = [
                "qr_item_id",
                "winery_id",
                "wine_name",
                "expires_at",
                "created_at",
                "updated_at",
            ]

            if not set(base_cols) <= cols:
                raise HTTPException(500, "Schema qr_wines non compatibile")

            col_names = [
                "qr_item_id",
                "winery_id",
                "wine_name",
                "expires_at",
                "created_at",
                "updated_at",
            ]
            values = [
                qr_item_id,
                int(winery_id),
                wine_name_final,
                expires_at,
                ts,
                ts,
            ]

            if "wine_master_id" in cols:
                col_names.append("wine_master_id")
                values.append(wine_master_id if wine_master_id > 0 else None)

            if "qr_duration_years" in cols:
                col_names.append("qr_duration_years")
                values.append(duration_years)

            if "vintage" in cols:
                col_names.append("vintage")
                values.append(vintage)

            if "lot" in cols:
                col_names.append("lot")
                values.append(lot)

            if "volume_ml" in cols:
                col_names.append("volume_ml")
                values.append(vol)

            if "alcohol" in cols:
                col_names.append("alcohol")
                values.append(alcohol)

            placeholders = ",".join(["%s"] * len(values))
            cols_sql = ",".join(col_names)

            try:
                cur.execute(
                    f"INSERT INTO qr_wines({cols_sql}) VALUES ({placeholders}) RETURNING id",
                    tuple(values),
                )
            except UniqueViolation as exc:
                conn.rollback()
                if exc.diag.constraint_name == QR_WINES_QR_ITEM_UNIQUE_CONSTRAINT:
                    return RedirectResponse(
                        url=(
                            f"/app/new-wine?winery_id={int(winery_id)}"
                            "&err=Esiste%20gi%C3%A0%20un%20vino%20per%20questo%20QR"
                        ),
                        status_code=303,
                    )
                raise
            wine_id = int(cur.fetchone()["id"])
            if gs1_code:
                cur.execute("""
                    INSERT INTO wine_gs1_lots(wine_id, gtin, lot) VALUES (%s,%s,%s)
                    ON CONFLICT (gtin, lot) DO NOTHING RETURNING wine_id
                """, (wine_id, gs1_code, lot))
                if not cur.fetchone():
                    conn.rollback()
                    raise HTTPException(409, "Esiste già un lotto con questo GTIN e codice.")

            try:
                cur.execute(
                    """
                    INSERT INTO credit_ledger
                      (user_id, credit_type, delta, reason, ref_table, ref_id, created_at)
                    VALUES
                      (%s, 'wine', %s, 'wine_lot_create', 'qr_wines', %s, %s)
                    """,
                    (owner_user_id, -credit_cost, wine_id, ts),
                )
            except CheckViolation as exc:
                if exc.diag.message_primary != "Insufficient available wine units":
                    raise
                conn.rollback()
                return no_credits(balance_wine - credit_cost)

            if invite_studio:
                _create_studio_invite_for_context(
                    cur,
                    winery_id=int(winery_id),
                    inviter_user_id=int(user["id"]),
                    studio_email=invite_studio_email,
                    wine_id=int(wine_id),
                )

            conn.commit()

    return RedirectResponse(f"/app/wine/{wine_id}/compliance#ingredienti", status_code=303)


# ============================================================
# NEW LABEL
# ============================================================

# Who may create but not edit can still finish a wine started by itself: it made
# the first label and that assignment is still active. When the winery grants
# editing in general, a read-only assignment is its choice and stays read-only.
_STARTED_BY_USER = """
  EXISTS (
     SELECT 1
     FROM wine_labels wl
     JOIN label_collaborators lc
       ON lc.wine_label_id=wl.id AND lc.collaborator_user_id=wl.created_by_user_id
     JOIN studio_clients sc ON sc.studio_user_id=lc.collaborator_user_id AND sc.winery_id=wl.winery_id
     WHERE wl.id=(SELECT MIN(first.id) FROM wine_labels first WHERE first.wine_id=qw.id)
       AND wl.created_by_user_id=%s AND lc.active=TRUE AND lc.can_view=TRUE
       AND sc.can_view=TRUE AND sc.can_create=TRUE AND sc.can_edit=FALSE)
"""

# Wines on which a studio may add a label: those still without labels if it may create, those where
# it already has an active assignment with edit permission, those it started.
_STUDIO_LABEL_FILTER = f"""
  AND (%s <> 'studio'
       OR (NOT EXISTS (SELECT 1 FROM wine_labels wl WHERE wl.wine_id=qw.id)
           AND EXISTS (SELECT 1 FROM studio_clients sc WHERE sc.studio_user_id=%s AND sc.winery_id=qw.winery_id
                         AND sc.can_view=TRUE AND sc.can_create=TRUE))
       OR {_STARTED_BY_USER}
       OR EXISTS (
          SELECT 1
          FROM wine_labels wl
          JOIN label_collaborators lc ON lc.wine_label_id=wl.id
          JOIN studio_clients sc ON sc.studio_user_id=lc.collaborator_user_id AND sc.winery_id=wl.winery_id
          WHERE wl.wine_id=qw.id AND lc.collaborator_user_id=%s
            AND lc.active=TRUE AND lc.can_view=TRUE AND lc.can_edit=TRUE
            AND sc.can_view=TRUE AND sc.can_edit=TRUE))
"""


def _require_label_assignment(cur, user: dict, wine_id: int) -> None:
    """A new label gives access to the wine: a studio may not use it to let itself in."""
    if (user.get("role") or "").lower().strip() != "studio":
        return
    cur.execute("SELECT 1 FROM wine_labels WHERE wine_id=%s LIMIT 1", (int(wine_id),))
    if not cur.fetchone():
        cur.execute(
            """
            SELECT 1 FROM qr_wines qw JOIN studio_clients sc ON sc.winery_id=qw.winery_id
            WHERE qw.id=%s AND sc.studio_user_id=%s AND sc.can_view=TRUE AND sc.can_create=TRUE
            """,
            (int(wine_id), int(user["id"])),
        )
        if not cur.fetchone():
            raise HTTPException(403, "Forbidden")
        return
    cur.execute(
        f"SELECT 1 FROM qr_wines qw WHERE qw.id=%s AND {_STARTED_BY_USER}",
        (int(wine_id), int(user["id"])),
    )
    if not cur.fetchone():
        require_studio_wine_assignment(user, int(wine_id), "edit")


def _lock_studio_link(cur, winery_id: int, studio_user_id: int) -> bool:
    """Hold until commit the link of this person with the winery; tell whether it may create.

    A change of its permissions in progress is awaited, and a later one waits for us.
    """
    cur.execute(
        """
        SELECT can_create FROM studio_clients /* security-review: selection-only */
        WHERE winery_id=%s AND studio_user_id=%s
        FOR SHARE
        """,
        (int(winery_id), int(studio_user_id)),
    )
    return any(row["can_create"] for row in cur.fetchall())


def _lock_label_creation(cur, user: dict, wine: dict, chosen_studio_id: int = 0) -> None:
    """Hold until commit what the assignment check reads.

    The one lock order is written in services/invitations.py.

    Labels of one wine are created one at a time, and a revocation in progress is
    awaited: the check that follows sees its result, and a later one waits for us.
    """
    wine_id = int(wine["wine_id"])
    is_studio = (user.get("role") or "").lower().strip() == "studio"
    lock_qr(cur, int(wine["qr_item_id"]))
    lock_wine_for_new_label(
        cur, wine_id=wine_id, winery_id=int(wine["winery_id"]), person_id=int(user["id"]) if is_studio else chosen_studio_id)
    if not is_studio:
        return
    if not _lock_studio_link(cur, int(wine["winery_id"]), int(user["id"])):
        raise HTTPException(403, "Forbidden")
    cur.execute(
        """
        SELECT lc.wine_label_id
        FROM label_collaborators lc
        JOIN wine_labels wl ON wl.id=lc.wine_label_id
        WHERE wl.wine_id=%s AND lc.collaborator_user_id=%s
        FOR SHARE OF lc
        """,
        (wine_id, int(user["id"])),
    )


def _hold_chosen_studio(cur, winery_id: int, studio_user_id: int) -> bool:
    """Hold until commit the link of the studio that receives the new label; tell whether it is there.

    _lock_label_creation holds it only if it already existed. It may appear right after, and be changed or
    removed before we finish. Call it before writing the label: links come before labels in the lock order.
    """
    cur.execute(
        """
        SELECT 1 FROM studio_clients /* security-review: selection-only */
        WHERE winery_id=%s AND studio_user_id=%s
        FOR SHARE
        """,
        (int(winery_id), int(studio_user_id)),
    )
    return cur.fetchone() is not None


def _admin_needs_winery(cur, user: dict, wine: dict) -> bool:
    """The label page opens to an admin only for the active winery: ask for it before creating anything."""
    return ((user.get("role") or "").lower().strip() == "admin"
            and _admin_active_winery_id(cur, int(user["id"])) != int(wine["winery_id"]))


def _created_label(cur, wine: dict, creation: str) -> int | None:
    """The label already created by the same form, read under the lock of _lock_label_creation."""
    cur.execute(
        """
        SELECT wl.id
        FROM qr_items qi
        JOIN wine_labels wl ON wl.id=(qi.payload->'label_creations'->>%s)::bigint AND wl.wine_id=%s
        WHERE qi.id=%s
        """,
        (creation, int(wine["wine_id"]), int(wine["qr_item_id"])),
    )
    row = cur.fetchone()
    return int(row["id"]) if row else None


def _mark_label_creation(cur, wine: dict, creation: str, label_id: int) -> None:
    """Like the lot, the mark lives in qr_items.payload: no extra table or column is needed."""
    cur.execute(
        """
        UPDATE qr_items
        SET payload=COALESCE(payload, '{}'::jsonb) || jsonb_build_object(
            'label_creations',
            COALESCE(payload->'label_creations', '{}'::jsonb) || jsonb_build_object(%s::text, %s::bigint))
        WHERE id=%s
        """,
        (creation, int(label_id), int(wine["qr_item_id"])),
    )


@router.get("/app/new-label", response_class=HTMLResponse)
def new_label_get(request: Request, msg: str = "", wine_id: int = 0):
    user = require_any_role(request, ("winery", "studio", "admin"))
    return _new_label_page(user, wine_id, msg=msg)


def _new_label_page(
    user: dict,
    wine_id: int = 0,
    *,
    msg: str = "",
    err: str = "",
    values: dict | None = None,
    status_code: int = 200,
) -> HTMLResponse:
    """The new label form. `values` puts back what was written after an error."""
    values = values or {}
    role = (user.get("role") or "").lower().strip()
    uid = int(user["id"])

    allowed = _allowed_winery_ids(user, need="view")

    if not allowed:
        return HTMLResponse(page(
            title="QRFACILE · Nuova etichetta",
            subtitle="Nuova etichetta",
            body_html="""
            <section class="newWineWrap">
              <div class="card">
                <div class="h2">Nessuna cantina disponibile</div>
                <div class="p">Non risultano cantine collegate a questo account.</div>
              </div>
            </section>
            """,
            role=role,
            user_email=user.get("email", ""),
            credits={"wine": 0, "generic": 0},
        ), status_code=200)

    # The save asks for the permission to create: list the lots of the wineries that give it.
    # Where nobody does the button is off, and the lots one already works on stay readable.
    allowed_create = [wid for wid in allowed if wid in set(_allowed_winery_ids(user, need="create"))]
    scope = allowed_create or allowed
    active_winery = None
    selected_wine = None
    filter_winery = None
    auto_assign_note = ""
    choose_winery_html = ""
    studios = []
    balances = {"wine": 0, "generic": 0}

    with pg() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            balances = _balances(cur, uid)

            if wine_id:
                selected_wine = _wine(cur, int(wine_id))

                if int(selected_wine["winery_id"]) not in allowed:
                    raise HTTPException(403, "Forbidden")

                _require_label_assignment(cur, user, int(wine_id))
                filter_winery = int(selected_wine["winery_id"])
                missing = _admin_needs_winery(cur, user, selected_wine)
            elif role == "admin":
                active_id = _admin_active_winery_id(cur, uid)
                missing = active_id not in allowed
                if not missing:
                    active_winery = _winery(cur, active_id)
                    scope = [active_id]
            else:
                missing = False

            # After an error the button stays on: once the winery is chosen the same form can be sent.
            if missing and not values:
                name = selected_wine.get("winery_name") or "" if selected_wine else ""
                which = f"{winery_word(name)}<b>{esc(name)}</b>" if selected_wine else "cantina su cui lavorare"
                choose_winery_html = f"""
        <div class="note" style="margin-top:10px">
          Prima scegli la {which}. {esc(ADMIN_CHOOSE)} Poi torna qui per creare l’etichetta.
        </div>
    """

            if filter_winery:
                cur.execute(
                    f"""
                    SELECT qw.id AS wine_id, qw.wine_name, qw.vintage, qw.lot,
                           qw.winery_id, w.name AS winery_name
                    FROM qr_wines qw
                    JOIN wineries w ON w.id = qw.winery_id
                    WHERE qw.winery_id=%s {_STUDIO_LABEL_FILTER}
                    ORDER BY lower(qw.wine_name), qw.id DESC
                    LIMIT 400
                    """,
                    (filter_winery, role, uid, uid, uid),
                )
            else:
                cur.execute(
                    f"""
                    SELECT qw.id AS wine_id, qw.wine_name, qw.vintage, qw.lot,
                           qw.winery_id, w.name AS winery_name
                    FROM qr_wines qw
                    JOIN wineries w ON w.id = qw.winery_id
                    WHERE qw.winery_id = ANY(%s) {_STUDIO_LABEL_FILTER}
                    ORDER BY w.name, lower(qw.wine_name), qw.id DESC
                    LIMIT 400
                    """,
                    (scope, role, uid, uid, uid),
                )

            wines = cur.fetchall() or []
            if selected_wine and all(int(w["wine_id"]) != int(selected_wine["wine_id"]) for w in wines):
                # The list has a limit: the lot asked for must be there anyway, or another one would be proposed.
                wines = [selected_wine, *wines]

            if filter_winery:
                studios = _connected_studios(cur, int(filter_winery))

                if role == "studio":
                    # Which other studios work for the winery is not their business.
                    studios = []
                elif len(studios) == 1:
                    who = (
                        (studios[0].get("company_name") or "").strip()
                        or (studios[0].get("email") or "Studio")
                    )
                    kind = "collaboratore" if studios[0].get("role") == "collaborator" else "studio"
                    auto_assign_note = f"""
                    <div class="note" style="margin-top:16px">
                      Questa cantina ha un solo {kind} collegato: <b>{esc(who)}</b>.<br>
                      Lavorerà su questa etichetta solo se lo scegli qui sotto.
                    </div>
                    """
                elif len(studios) > 1:
                    auto_assign_note = """
                    <div class="note" style="margin-top:16px">
                      Questa cantina ha più studi o collaboratori collegati: se vuoi affidare l’etichetta a uno di loro, sceglilo qui sotto.
                    </div>
                    """

    can_create = filter_winery in allowed_create if filter_winery else bool(allowed_create)
    create_disabled = "" if can_create and wines and not choose_winery_html else " disabled"
    no_create_html = "" if can_create else """
        <div class="note" style="margin-top:16px">
          Per creare un’etichetta chiedi alla cantina il permesso di creare.
        </div>
    """
    no_lot_html = ""
    if can_create and not wines:
        why = (
            "Qui trovi i lotti ancora senza etichette e quelli affidati a te: ora non ce ne sono. "
            "Crea un nuovo lotto, oppure chiedi alla cantina di affidartene uno."
            if role == "studio" else
            "Non c’è ancora nessun lotto. Crea prima il lotto: poi potrai aggiungere le sue etichette."
        )
        # The owner of one winery finds it already chosen in the new lot page.
        lot_href = "/app/new-wine" + (f"?winery_id={scope[0]}" if len(scope) == 1 and role != "winery" else "")
        no_lot_html = f"""
        <div class="note" style="margin-top:10px">
          {why}
          <div style="margin-top:12px"><a class="btn btn-primary" href="{lot_href}">Crea un lotto</a></div>
        </div>
        """
    active_winery_html = "" if not active_winery else f"""
        <div class="note" style="margin-top:10px">
          Lavori per <b>{esc(active_winery.get("name") or "")}</b>: qui ci sono solo i suoi lotti.
          Per un’altra cantina: {esc(ADMIN_CHOOSE)}
        </div>
    """

    options = []
    sel_id = int(selected_wine["wine_id"]) if selected_wine else 0
    if not wines:
        options.append("<option value=''>Nessun lotto disponibile</option>")
    elif not sel_id and len(wines) > 1:
        # With more lots the label must not land on the first one of the list.
        options.append("<option value='' selected>— Scegli il lotto —</option>")

    for w in wines:
        wid = int(w["wine_id"])
        label = f"{w.get('winery_name','-')} · {w.get('wine_name','-')}"

        if w.get("vintage"):
            label += f" ({w.get('vintage')})"

        if w.get("lot"):
            label += f" · lotto {w.get('lot')}"

        selected = "selected" if sel_id and wid == sel_id else ""
        options.append(f"<option value='{wid}' {selected}>{esc(label)}</option>")

    subtitle = "Crea nuova etichetta"

    if selected_wine:
        subtitle = f"Etichetta per {esc(selected_wine.get('wine_name') or '')}"

    actions = (
        pill(f"QR vino disponibili: {balances.get('wine', 0)}", "green") + " " +
        top_actions(
            ("/app/start", "Menu"),
            ("/app/dashboard", "Dashboard"),
            ("/app/labels/search", "Ricerca avanzata"),
            ("/logout", "Esci"),
        )
    )

    msg_html = ""
    if msg:
        msg_html = f"""
        <div class="note note-ok" role="status" style="margin-top:18px">
          <b>OK:</b> {esc(msg)}
        </div>
        """
    creation_key = values.get("creation_key") or secrets.token_urlsafe(24)
    lot_invalid = ' aria-invalid="true"' if err == CHOOSE_LOT else ""

    def choices(field: str, *pairs: tuple[str, str]) -> str:
        return "".join(
            f'<option value="{value}"{" selected" if value == values.get(field) else ""}>{text}</option>'
            for value, text in pairs
        )

    type_options = choices("label_type", ("front", "Fronte"), ("back", "Retro"))
    language_options = choices(
        "language", ("it", "Italiano"), ("en", "English"), ("de", "Deutsch"), ("fr", "Français"), ("es", "Español"))
    studio_select_html = ""
    if role in ("winery", "admin") and filter_winery:
        studio_select_html = _studio_assignment_box(
            section_no=3,
            studios=studios,
            # An invitation needs its sender: the admin can neither deliver it nor send it again.
            invite_enabled=role == "winery",
            context="Decidi subito chi lavora su questa etichetta. Puoi cambiare studio dalla scheda etichetta.",
            invite_email=values.get("invite_studio_email") or "",
            email_error=err.startswith(INVITE_EMAIL_ERROR),
            assigned_id=values.get("assigned_studio_user_id") or 0,
            studio_error=err == CHOOSE_STUDIO,
            unclear=err == CHOOSE_WHO,
        )

    body = f"""
    <section class="newWineWrap">
      <div class="newWineHero">
        <div>
          <div class="newWineEyebrow">Etichette</div>
          <h1 class="h1" style="margin:0">{subtitle}</h1>
          <div class="p">
            Seleziona un lotto e crea una nuova etichetta fronte o retro.
            Lo studio deve avere il permesso di creare.
          </div>
          {msg_html}
          {auto_assign_note}
        </div>

        <div class="newWineHeroCard">
          <div class="newWineHeroCardTitle">Chi pubblica</div>
          <div class="newWineCreditValue">✓</div>
          <div class="newWineHeroCardText">
            Pubblica sempre la cantina, mai lo studio.
          </div>
        </div>
      </div>

      <form class="card newWineForm" method="post" action="/app/new-label/create">
        <input type="hidden" name="creation_key" value="{esc(creation_key)}" autocomplete="off">
        <div class="newWineSectionTitle">
          <span>1</span>
          <div>
            <b>Lotto di riferimento</b>
            <small>Scegli il lotto a cui collegare la nuova etichetta.</small>
          </div>
        </div>

        <label for="f-wine_id">Lotto</label>
        <select id="f-wine_id" name="wine_id" required{lot_invalid}>
          {''.join(options)}
        </select>
        {no_lot_html}
        {active_winery_html}
        {choose_winery_html}

        <div class="newWineSectionTitle" style="margin-top:24px">
          <span>2</span>
          <div>
            <b>Tipo etichetta</b>
            <small>Imposta lato, lingua e nome interno facoltativo.</small>
          </div>
        </div>

        <div class="newWineGrid3">
          <div>
            <label for="f-label_type">Tipo etichetta</label>
            <select id="f-label_type" name="label_type">
              {type_options}
            </select>
          </div>

          <div>
            <label for="f-language">Lingua</label>
            <select id="f-language" name="language">
              {language_options}
            </select>
          </div>

          <div>
            <label for="f-title_override">Nome interno opzionale</label>
            <input id="f-title_override" class="input" name="title_override" placeholder="es. Retro per il Regno Unito" value="{esc(values.get("title_override") or "")}">
          </div>
        </div>

        {studio_select_html}
        {no_create_html}
        <div class="newWineActions">
          <button class="btn btn-primary" type="submit"{create_disabled}>Crea etichetta</button>
          <a class="btn" href="/app/labels/search">Vai alla ricerca</a>
        </div>

        <div class="note" style="margin-top:16px">
          <b>Pubblica sempre la cantina.</b> Lo studio può preparare file e immagini.
        </div>
      </form>

      <style>
        .newWineWrap {{
          max-width:1180px;
          margin:0 auto;
        }}

        .newWineHero {{
          border:1px solid rgba(2,8,23,.08);
          border-radius:28px;
          overflow:hidden;
          box-shadow:0 24px 80px rgba(2,8,23,.08);
          background:
            radial-gradient(circle at 8% 12%, rgba(191,245,230,.58), transparent 34%),
            radial-gradient(circle at 92% 8%, rgba(207,232,255,.58), transparent 34%),
            linear-gradient(135deg,rgba(255,255,255,.96),rgba(248,252,250,.92));
          padding:30px;
          display:grid;
          grid-template-columns:minmax(0,1.4fr) 260px;
          gap:24px;
          align-items:end;
        }}

        .newWineEyebrow {{
          display:inline-flex;
          padding:7px 12px;
          border-radius:999px;
          background:rgba(20,184,166,.10);
          color:#0f766e;
          font-size:12px;
          font-weight:950;
          letter-spacing:.08em;
          text-transform:uppercase;
        }}

        .newWineHeroCard {{
          border:1px solid rgba(2,8,23,.08);
          background:rgba(255,255,255,.72);
          border-radius:24px;
          padding:18px;
          box-shadow:0 18px 45px rgba(2,8,23,.06);
        }}

        .newWineHeroCardTitle {{
          color:#64748b;
          font-size:12px;
          font-weight:950;
          letter-spacing:.08em;
          text-transform:uppercase;
        }}

        .newWineCreditValue {{
          margin-top:10px;
          font-size:46px;
          line-height:1;
          font-weight:950;
        }}

        .newWineHeroCardText {{
          margin-top:8px;
          color:#64748b;
          font-size:13px;
          font-weight:800;
          line-height:1.35;
        }}

        .newWineForm {{
          margin-top:18px;
          padding:26px;
        }}

        .newWineSectionTitle {{
          display:flex;
          gap:12px;
          align-items:flex-start;
          margin-bottom:14px;
        }}

        .newWineSectionTitle span {{
          width:34px;
          height:34px;
          border-radius:13px;
          display:flex;
          align-items:center;
          justify-content:center;
          background:linear-gradient(135deg,rgba(191,245,230,.92),rgba(207,232,255,.92));
          font-weight:950;
          flex:0 0 auto;
        }}

        .newWineSectionTitle b {{
          display:block;
          font-size:17px;
          font-weight:950;
        }}

        .newWineSectionTitle small {{
          display:block;
          margin-top:3px;
          color:#64748b;
          font-weight:750;
          line-height:1.35;
        }}

        .newWineGrid2 {{
          display:grid;
          grid-template-columns:1fr 1fr;
          gap:16px;
        }}

        .newWineGrid3 {{
          display:grid;
          grid-template-columns:1fr 1fr 1fr;
          gap:16px;
        }}

        .newWineActions {{
          margin-top:22px;
          display:flex;
          gap:12px;
          flex-wrap:wrap;
        }}

        .newWineWorkBox {{
          border:1px solid rgba(2,8,23,.08);
          border-radius:18px;
          background:rgba(248,250,252,.72);
          padding:16px;
          display:grid;
          gap:12px;
        }}

        .newWineWorkOption {{
          display:flex;
          gap:12px;
          align-items:flex-start;
          border:1px solid rgba(2,8,23,.08);
          border-radius:14px;
          background:white;
          padding:13px 14px;
          cursor:pointer;
        }}

        .newWineWorkOption input {{
          margin-top:4px;
        }}

        .newWineWorkOption b,
        .newWineWorkOption small {{
          display:block;
        }}

        .newWineWorkOption small {{
          margin-top:3px;
          color:#64748b;
          line-height:1.35;
        }}

        .newWineWorkNested {{
          padding:0 4px 4px 30px;
        }}

        @media(max-width:950px) {{
          .newWineHero {{
            grid-template-columns:1fr;
          }}

          .newWineGrid2,
          .newWineGrid3 {{
            grid-template-columns:1fr;
          }}
        }}

        @media(max-width:560px) {{
          .newWineHero,
          .newWineForm {{
            padding:22px;
          }}

          .newWineActions .btn {{
            width:100%;
          }}
        }}
      </style>
    </section>
    """

    return HTMLResponse(page(
        title="QRFACILE · Nuova etichetta",
        subtitle="Nuova etichetta",
        body_html=body,
        actions_html=actions,
        msg="",
        err=err,
        user_email=user.get("email", ""),
        role=role,
        credits=balances,
    ), status_code=status_code)


@router.post("/app/new-label/create")
def new_label_create(
    request: Request,
    wine_id: str = Form(""),
    label_type: str = Form("front"),
    language: str = Form("it"),
    title_override: str = Form(""),
    studio_work_mode: str = Form("self"),
    assigned_studio_user_id: int = Form(0),
    invite_studio_email: str = Form(""),
    creation_key: str = Form(""),
):
    require_csrf_or_same_origin(request)
    user = require_any_role(request, ("winery", "studio", "admin"))

    if creation_key and not re.fullmatch(r"[A-Za-z0-9_-]{20,80}", creation_key):
        raise HTTPException(422, "La pagina non era più valida. Torna indietro, ricaricala e riprova.")

    def form_again(message: str, chosen_wine: int = 0) -> HTMLResponse:
        return _new_label_page(
            user, chosen_wine, err=message, status_code=422,
            values={
                "creation_key": creation_key, "label_type": label_type, "language": language,
                "title_override": title_override, "invite_studio_email": invite_studio_email,
                "assigned_studio_user_id": assigned_studio_user_id,
            },
        )

    role = (user.get("role") or "").lower().strip()
    work_mode = (studio_work_mode or "self").strip().lower()
    lot_text = str(wine_id or "").strip()
    chosen_id = int(lot_text) if re.fullmatch(r"[0-9]{1,18}", lot_text) else 0
    if not chosen_id:
        return form_again(CHOOSE_LOT)

    with pg() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            wine = _wine(cur, chosen_id)

    require_any_role(
        request,
        ("winery", "studio", "admin"),
        winery_id=int(wine["winery_id"]),
        need="create",
    )

    if role == "admin" and work_mode == "invite":
        raise HTTPException(403, "Solo la cantina può invitare uno studio.")
    if role == "winery" and work_mode == "invite" and not _invite_email(invite_studio_email):
        return form_again(f"{INVITE_EMAIL_ERROR} L’etichetta non è stata creata.", chosen_id)
    with pg() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            needs_winery = _admin_needs_winery(cur, user, wine)
    if needs_winery:
        return form_again(
            f"Prima scegli la {winery_word(wine.get('winery_name'))}{wine.get('winery_name') or ''}. {ADMIN_CHOOSE} "
            "Poi torna qui e premi di nuovo «Crea etichetta». L’etichetta non è stata creata.", chosen_id)
    if role != "studio" and work_mode not in ("connected", "invite") and assigned_studio_user_id:
        return form_again(CHOOSE_WHO, chosen_id)

    lt = (label_type or "front").strip().lower()

    if lt not in ("front", "back"):
        lt = "front"

    lang = (language or "it").strip().lower()

    if len(lang) > 5:
        lang = "it"

    tovr = (title_override or "").strip()[:120] or None
    ts = now()

    # Same form and same data = same request sent twice, as for the new lot.
    creation = ""
    if creation_key:
        creation = hashlib.sha256(json.dumps([
            creation_key, int(user["id"]), lt, lang, tovr, studio_work_mode, assigned_studio_user_id, invite_studio_email,
        ]).encode()).hexdigest()

    with pg() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            if work_mode == "invite":
                lock_winery_for_invitation(cur, int(wine["winery_id"]))
            _lock_label_creation(cur, user, wine, int(assigned_studio_user_id or 0) if work_mode == "connected" else 0)
            _require_label_assignment(cur, user, int(wine["wine_id"]))
            existing_id = _created_label(cur, wine, creation) if creation else None
            if existing_id:
                conn.rollback()
                return RedirectResponse(f"/app/label/{existing_id}", status_code=303)
            if role != "studio" and work_mode == "connected" and not _hold_chosen_studio(
                cur, int(wine["winery_id"]), int(assigned_studio_user_id or 0)
            ):
                conn.rollback()
                return form_again(CHOOSE_STUDIO, chosen_id)
            cur.execute(
                """
                INSERT INTO wine_labels
                  (wine_id, winery_id, qr_item_id, label_type, language, title_override,
                   active, public_enabled, created_at, updated_at, created_by_user_id)
                VALUES
                  (%s,%s,%s,%s,%s,%s, TRUE, FALSE, %s, %s, %s)
                RETURNING id
                """,
                (
                    int(wine["wine_id"]),
                    int(wine["winery_id"]),
                    int(wine["qr_item_id"]),
                    lt,
                    lang,
                    tovr,
                    ts,
                    ts,
                    int(user["id"]),
                ),
            )
            label_id = int(cur.fetchone()["id"])
            assign_wine_invitees(cur, wine_id=int(wine["wine_id"]), label_id=label_id)

            # Assegnazione studio semplificata:
            # - se crea uno studio, assegniamo lo studio stesso;
            # - se cantina/admin sceglie uno studio dal menu, assegniamo quello;
            # - altrimenti il lavoro resta alla cantina, come ha scelto.
            if role == "studio":
                _assign_connected_studio_to_label(
                    cur,
                    int(label_id),
                    int(wine["winery_id"]),
                    int(user["id"]),
                )
            elif work_mode == "connected":
                if not _assign_connected_studio_to_label(
                    cur,
                    int(label_id),
                    int(wine["winery_id"]),
                    int(assigned_studio_user_id or 0),
                ):
                    conn.rollback()
                    return form_again(CHOOSE_STUDIO, chosen_id)
            elif work_mode == "invite":
                _create_studio_invite_for_context(
                    cur,
                    winery_id=int(wine["winery_id"]),
                    inviter_user_id=int(user["id"]),
                    studio_email=invite_studio_email,
                    wine_id=int(wine["wine_id"]),
                    label_id=int(label_id),
                )

            if creation:
                _mark_label_creation(cur, wine, creation, label_id)
            conn.commit()

    return RedirectResponse(f"/app/label/{label_id}", status_code=303)
