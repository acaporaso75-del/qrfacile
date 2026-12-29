# /opt/qrfacile/qrfacile_app/label_hub_ui.py

from datetime import datetime, timezone

from fastapi import APIRouter, Request, HTTPException
from fastapi.responses import HTMLResponse
from psycopg.rows import dict_row

from qrfacile_app.db import pg
from qrfacile_app.auth_core import require_any_role
from qrfacile_app.g5_persona import ADMIN_CHOOSE, is_collaborator
from qrfacile_app.g6_parole import permission_words
from qrfacile_app.ui_shell import page, top_actions, esc, pill
from qrfacile_app.wine_compliance_engine_ui import italian_datetime

router = APIRouter()


def _fmt_ts(ts: int | None) -> str:
    if not ts:
        return "-"
    try:
        return italian_datetime(datetime.fromtimestamp(int(ts), timezone.utc))
    except Exception:
        return "-"


def _admin_active_winery_id(cur, user_id: int) -> int | None:
    cur.execute("SELECT admin_active_winery_id FROM users WHERE id=%s LIMIT 1", (int(user_id),))
    r = cur.fetchone() or {}
    wid = r.get("admin_active_winery_id")
    return int(wid) if wid else None


def _load_label(cur, label_id: int) -> dict:
    cur.execute(
        """
        SELECT
          wl.id AS label_id,
          wl.winery_id,
          wl.wine_id,
          wl.qr_item_id,
          wl.label_type,
          wl.language,
          wl.title_override,
          wl.lot_override,
          wl.public_enabled,
          wl.updated_at,
          wl.created_by_user_id,
          qw.wine_name,
          qw.vintage,
          qw.lot AS wine_lot,
          w.name AS winery_name,
          w.owner_user_id,
          qi.slug
        FROM wine_labels wl
        JOIN qr_wines qw ON qw.id = wl.wine_id
        JOIN wineries w ON w.id = wl.winery_id
        JOIN qr_items qi ON qi.id = wl.qr_item_id
        WHERE wl.id=%s
        LIMIT 1
        """,
        (int(label_id),),
    )
    r = cur.fetchone()
    if not r:
        raise HTTPException(404, "Etichetta non trovata")
    return r


def _studio_can_access_label(cur, studio_user_id: int, label_id: int, winery_id: int) -> bool:
    """
    Lo studio può aprire l'hub etichetta solo se:
    - è collegato alla cantina (studio_clients.can_view=TRUE)
    - ed è assegnato a questa etichetta con label_collaborators.active=TRUE e can_view=TRUE
    """
    cur.execute(
        """
        SELECT 1
        FROM label_collaborators lc
        JOIN studio_clients sc
          ON sc.studio_user_id=lc.collaborator_user_id
         AND sc.winery_id=%s
        WHERE lc.wine_label_id=%s
          AND lc.collaborator_user_id=%s
          AND lc.active=TRUE
          AND lc.can_view=TRUE
          AND sc.can_view=TRUE
        LIMIT 1
        """,
        (int(winery_id), int(label_id), int(studio_user_id)),
    )
    return bool(cur.fetchone())


def _connected_studios_for_label(cur, label_id: int, only_user_id: int | None = None) -> list[dict]:
    """Studi assegnati all'etichetta; con only_user_id soltanto quell'utente."""
    cur.execute(
        """
        SELECT
          lc.collaborator_user_id,
          lc.can_view,
          lc.can_edit,
          lc.can_media,
          lc.can_export,
          lc.can_publish,
          lc.active,
          u.email,
          COALESCE(s.company_name, '') AS company_name
        FROM label_collaborators lc
        JOIN users u ON u.id = lc.collaborator_user_id
        LEFT JOIN studios s ON s.user_id = u.id
        WHERE lc.wine_label_id=%s
          AND lc.active=TRUE
          AND (%s::bigint IS NULL OR lc.collaborator_user_id=%s::bigint)
        ORDER BY lc.collaborator_user_id
        """,
        (int(label_id), only_user_id, only_user_id),
    )
    return cur.fetchall() or []


def _columns(cur, table: str) -> set[str]:
    cur.execute(
        """
        SELECT column_name
        FROM information_schema.columns
        WHERE table_schema='public' AND table_name=%s
        """,
        (table,),
    )
    return {r["column_name"] for r in (cur.fetchall() or [])}


def _pending_invites_for_label(cur, label_id: int) -> dict[str, int]:
    """Inviti che, accettati, affidano questa etichetta, contati per tipo: «label» solo lei, «wine» tutto il vino. È la regola del cruscotto."""
    if not {"invite_type", "wine_id", "label_id", "status"} <= _columns(cur, "invites"):
        return {}
    cur.execute(
        """
        SELECT i.invite_type, COUNT(*)::int AS cnt
        FROM invites i
        JOIN wine_labels wl ON wl.id=%s AND wl.winery_id=i.winery_id
        WHERE i.status='pending' AND i.expires_at > now()
          AND ((i.invite_type='wine' AND i.wine_id=wl.wine_id) OR (i.invite_type='label' AND i.label_id=wl.id))
        GROUP BY i.invite_type
        """,
        (int(label_id),),
    )
    return {row["invite_type"]: int(row["cnt"]) for row in (cur.fetchall() or [])}


@router.get("/app/label/{label_id}", response_class=HTMLResponse)
def label_hub(request: Request, label_id: int):
    user = require_any_role(request, ("winery", "studio", "admin"))
    role = (user.get("role") or "").lower().strip()
    uid = int(user["id"])
    collaborator = is_collaborator(request)

    with pg() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            label = _load_label(cur, int(label_id))

            # ======================
            # ACL
            # ======================
            if role == "winery":
                if int(label["owner_user_id"]) != uid:
                    raise HTTPException(403, "Forbidden")

            elif role == "admin":
                active_wid = _admin_active_winery_id(cur, uid)
                if not active_wid:
                    raise HTTPException(403, f"Prima scegli la cantina su cui lavorare. {ADMIN_CHOOSE}")
                if int(active_wid) != int(label["winery_id"]):
                    raise HTTPException(403, f"Questa etichetta è di un'altra cantina. {ADMIN_CHOOSE}")

            elif role == "studio":
                if not _studio_can_access_label(cur, uid, int(label_id), int(label["winery_id"])):
                    raise HTTPException(403, "Forbidden")

            # Uno studio vede solo il proprio accesso, mai nomi ed email di altri studi.
            only_user_id = uid if role == "studio" else None
            # Degli inviti si parla solo a chi li manda. Prima gli inviti, poi gli affidati: chi accetta proprio ora non sparisce da tutti e due.
            pending_invites = _pending_invites_for_label(cur, int(label_id)) if role in ("winery", "admin") else {}
            assigned_studios = _connected_studios_for_label(cur, int(label_id), only_user_id)

    wine_name = esc(label.get("wine_name") or "")
    winery_name = esc(label.get("winery_name") or "")
    vintage = esc(label.get("vintage") or "")
    lot = esc(label.get("wine_lot") or "")
    slug = esc(label.get("slug") or "")
    updated = _fmt_ts(label.get("updated_at"))
    pub = bool(label.get("public_enabled"))

    badge_status = pill("Attiva", "green") if pub else pill("Bozza", "warn")

    # =========================
    # STUDIO BOX
    # =========================
    studio_box = ""

    if assigned_studios:
        cards = []
        for srow in assigned_studios:
            studio_name = (srow.get("company_name") or "").strip() or (srow.get("email") or "Senza nome")

            cards.append(f"""
            <div class="card" style="margin-top:10px">
              <div class="h2">{esc(studio_name)}</div>
              <div class="p" style="margin-top:6px">
                Permessi: {esc(permission_words(srow))}
              </div>
            </div>
            """)

        box_title = "Chi lavora su questa etichetta?"
        box_text = "Questa etichetta è assegnata a chi è indicato qui sotto."
        if role == "studio":
            box_title = "Il tuo accesso"
            box_text = "Questa etichetta è assegnata a te." if collaborator else "Questa etichetta è assegnata al tuo studio."

        invite_note = "C’è un invito in attesa.<br>" if pending_invites else ""
        studio_box = f"""
        <div class="card" style="margin-top:14px;border-left:4px solid rgba(34,197,94,.55)">
          <div class="h2">{box_title}</div>
          <div class="p">
            <span class="pill pill-green">Etichetta assegnata</span><br>
            {box_text}
            {invite_note}
            La pubblicazione resta sotto il controllo della cantina o dell’amministratore.
          </div>
          {''.join(cards)}
          {f"<div style='margin-top:12px'><a class='btn' href='/app/label/{int(label_id)}/acl'>Cambia studio o collaboratore</a></div>" if role in ('winery', 'admin') else ""}
        </div>
        """
    elif role in ("winery", "admin") and pending_invites:
        invited_for = " e ".join(words for kind, words in (("label", "per questa etichetta"), ("wine", "per tutto il vino"))
                                 if pending_invites.get(kind))
        studio_box = f"""
        <div class="card" style="margin-top:14px;border-left:4px solid rgba(245,158,11,.55)">
          <div class="h2">Chi lavora su questa etichetta?</div>
          <div class="p">
            <span class="pill pill-warn">Invito in attesa</span><br>
            È stato mandato un invito {invited_for}. Lo studio o il collaboratore apparirà qui dopo averlo accettato.
          </div>
          <div style="margin-top:12px;display:flex;gap:10px;flex-wrap:wrap">
            <a class="btn" href="/app/label/{int(label_id)}/acl">Assegna a studio o collaboratore</a>
            <a class="btn" href="/app/winery/settings">Inviti, studi e collaboratori</a>
          </div>
        </div>
        """
    elif role in ("winery", "admin"):
        studio_box = f"""
        <div class="card" style="margin-top:14px">
          <div class="h2">Chi lavora su questa etichetta?</div>
          <div class="p">
            <span class="pill pill-muted">Gestisco io</span><br>
            Nessuno studio o collaboratore è ancora assegnato a questa etichetta.
            Puoi sceglierne uno fra quelli collegati alla cantina.
          </div>
          <div style="margin-top:12px;display:flex;gap:10px;flex-wrap:wrap">
            <a class="btn btn-primary" href="/app/label/{int(label_id)}/acl">Assegna a studio o collaboratore</a>
            <a class="btn" href="/app/winery/settings">Studi e collaboratori</a>
          </div>
        </div>
        """

    # ======================
    # AZIONI HEADER
    # ======================
    actions = top_actions(
        (f"/app/wine/{int(label['wine_id'])}", "← Vino"),
        ("/app/dashboard", "Dashboard"),
        ("/app/labels/search", "Ricerca"),
        ("/logout", "Esci"),
    )

    # ======================
    # BODY
    # ======================
    open_public_btn = f"<a class='btn btn-primary' target='_blank' href='/e/{slug}'>Apri pagina pubblica</a>" if pub and slug else ""

    until = "la cantina non la pubblica" if role == "studio" else "non la pubblichi"
    draft_note = "" if pub else f"<div class='note' style='margin-top:12px'>Non pubblicata: resta in bozza finché {until}.</div>"

    studio_context_banner = ""
    if role == "studio":
        studio_context_banner = f"""
        <div class="card" style="margin-top:14px;border-left:4px solid rgba(59,130,246,.55);background:linear-gradient(135deg,rgba(239,246,255,.92),rgba(236,253,245,.88))">
          <div class="h2">{"Accesso collaboratore" if collaborator else "Accesso Studio Grafico"}</div>
          <div class="p" style="margin-top:8px">
            Stai lavorando come <b>{"collaboratore" if collaborator else "studio grafico"}</b> per la cantina:
            <b>{winery_name}</b>.<br>
            La pubblicazione e la gestione proprietaria restano alla cantina.
          </div>
        </div>
        """

    body = f"""
    {studio_context_banner}

    <div class="h1" style="margin-top:14px">
      Etichetta #{int(label_id)} {badge_status}
    </div>

    <div class="p">
      {winery_name} · {wine_name} {("· " + vintage) if vintage else ""}
    </div>

    <div class="note" style="margin-top:12px">
      Lotto: <b>{lot or "-"}</b> · Codice pagina: <span class="mono">{slug or "-"}</span> · Aggiornata: {updated}
    </div>

    <div class="card" style="margin-top:14px">
      <div style="display:flex;gap:10px;flex-wrap:wrap">
        <a class="btn" href="/app/wine/{int(label['wine_id'])}/images">Immagini</a>
        <a class="btn" href="/app/wine/{int(label['wine_id'])}/compliance">Dati obbligatori</a>
        <a class="btn" href="/app/label/{int(label_id)}/history">Storico</a>
        {'' if role == 'studio' else f'<a class="btn" href="/app/label/{int(label_id)}/acl">Studio o collaboratore</a>'}
        {open_public_btn}
      </div>

      {draft_note}
    </div>

    {studio_box}

    <div class="note" style="margin-top:16px">
      Ordine consigliato: <b>immagini, dati obbligatori, poi il QR da scaricare</b>.
      La pubblicazione la fa sempre la cantina o l’amministratore.
    </div>
    """

    return HTMLResponse(
        page(
            title="QRFACILE",
            subtitle="Etichetta",
            body_html=body,
            actions_html=actions,
            user_email=user.get("email", ""),
            role=role,
            credits=None,
        )
    )
