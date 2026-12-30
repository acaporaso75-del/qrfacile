import io
import re
import zipfile

from fastapi import APIRouter, Request, HTTPException
from fastapi.responses import StreamingResponse, HTMLResponse
from psycopg.rows import dict_row

from qrfacile_app.db import pg
from qrfacile_app.bulk_tools import nothing_to_print, skipped_reasons
from qrfacile_app.auth_core import require_any_role, studio_allowed_wineries, winery_id_for_owner
from qrfacile_app.g6_parole import label_type_name, language_words
from qrfacile_app.services.collaboration_access import EXPORT_NOTE
from qrfacile_app.ui_shell import page, top_actions, esc, pill

# QR
import qrcode
from PIL import Image
try:
    import segno
except Exception:
    segno = None

router = APIRouter()
ZIP_LIMIT = 100
SEARCH_LIMIT = 200


def _sanitize_filename(s: str) -> str:
    s = (s or "").strip()
    s = re.sub(r"[^a-zA-Z0-9_\-\.]+", "_", s)
    s = re.sub(r"_+", "_", s).strip("_")
    return s[:140] if s else "file"


def _qr_url(request: Request, slug: str) -> str:
    base = getattr(request.app.state, "app_base_url", "").rstrip("/")
    if not base:
        base = f"{request.url.scheme}://{request.headers.get('host','localhost:8000')}"
    return f"{base}/e/{slug}"


def _qr_png(url: str) -> bytes:
    if segno:
        qr = segno.make(url, micro=False)
        bio = io.BytesIO()
        qr.save(bio, kind="png", scale=10, border=4)
        return bio.getvalue()
    img = qrcode.make(url)
    bio = io.BytesIO()
    img.save(bio, format="PNG")
    return bio.getvalue()


def _qr_jpg(url: str) -> bytes:
    png = _qr_png(url)
    img = Image.open(io.BytesIO(png))
    if img.mode != "RGB":
        img = img.convert("RGB")
    bio = io.BytesIO()
    img.save(bio, format="JPEG", quality=92, optimize=True, progressive=True)
    return bio.getvalue()


def _qr_svg(url: str) -> bytes:
    if not segno:
        raise HTTPException(501, "SVG non disponibile: installa segno")
    qr = segno.make(url, micro=False)
    bio = io.BytesIO()
    qr.save(bio, kind="svg", border=4, xmldecl=True)
    return bio.getvalue()


def _admin_active_winery_id(cur, user_id: int) -> int | None:
    cur.execute("SELECT admin_active_winery_id FROM users WHERE id=%s LIMIT 1", (int(user_id),))
    r = cur.fetchone() or {}
    wid = r.get("admin_active_winery_id")
    return int(wid) if wid else None


def _allowed_wineries(cur, user: dict) -> list[int]:
    role = (user.get("role") or "").lower().strip()

    if role == "admin":
        active = _admin_active_winery_id(cur, int(user["id"]))
        return [active] if active else []

    if role == "studio":
        return studio_allowed_wineries(int(user["id"]), need="view")

    wid = winery_id_for_owner(int(user["id"]))
    return [wid] if wid else []


def _had_access(cur, user: dict, role: str, winery_id: int) -> bool:
    """
    True se l'utente conosce già questa cantina, pur non potendola aprire ora:
    - admin: la cantina esiste ma non è quella scelta come attiva
    - studio: resta traccia di un suo accesso, tolto o revocato
    Serve solo a scegliere il messaggio: non concede alcun permesso.
    """
    if role == "admin":
        cur.execute("SELECT 1 FROM wineries WHERE id=%s", (winery_id,))
        return cur.fetchone() is not None
    if role != "studio":
        return False

    uid = int(user["id"])
    cur.execute(
        """
        SELECT 1 FROM studio_clients /* security-review: selection-only */
        WHERE studio_user_id=%s AND winery_id=%s
        UNION ALL
        SELECT 1
        FROM label_collaborators lc
        JOIN wine_labels wl ON wl.id=lc.wine_label_id
        WHERE lc.collaborator_user_id=%s AND wl.winery_id=%s
        LIMIT 1
        """,
        (uid, winery_id, uid, winery_id),
    )
    if cur.fetchone():
        return True

    # La revoca cancella studio_clients: può restare solo l'invito accettato.
    cur.execute("SELECT to_regclass('invitation_grants') IS NOT NULL AS present")
    if not cur.fetchone()["present"]:
        return False
    cur.execute(
        """
        SELECT 1
        FROM invitation_grants g
        LEFT JOIN wine_labels wl ON g.scope_type='label' AND wl.id=g.scope_id
        LEFT JOIN qr_wines qw ON g.scope_type='wine' AND qw.id=g.scope_id
        WHERE g.user_id=%s
          AND %s = CASE g.scope_type WHEN 'winery' THEN g.scope_id
                                     WHEN 'label' THEN wl.winery_id
                                     ELSE qw.winery_id END
        LIMIT 1
        """,
        (uid, winery_id),
    )
    return cur.fetchone() is not None


def _inactive_winery_page(cur, user: dict, role: str, allowed: list[int]) -> HTMLResponse:
    """
    Pagina per una cantina non attiva, senza alcun suo dato. Resta 403: la
    richiesta è rifiutata come prima, cambia solo la spiegazione.
    """
    cur.execute(
        "SELECT id, name FROM wineries WHERE id = ANY(%s) ORDER BY lower(name)",
        (allowed,),
    )
    wineries = cur.fetchall() or []

    if role == "admin":
        text = "La cantina richiesta non è quella attiva. Per lavorarci, impostala come attiva dalla pagina Admin."
        choice = '<a class="btn btn-primary" href="/admin">Scegli la cantina attiva</a>'
    else:
        text = "Il tuo account non ha più un accesso attivo a questa cantina. Per riaverlo, chiedi alla cantina un nuovo invito."
        choice = ""
        if wineries:
            opts = "".join(f"<option value='{int(w['id'])}'>{esc(w['name'])}</option>" for w in wineries)
            choice = f"""
            <form method="get" action="/app/labels/search" class="row" style="gap:10px;flex-wrap:wrap;align-items:flex-end">
              <div style="min-width:220px">
                <label for="other-winery">Scegli un'altra cantina</label>
                <select id="other-winery" name="winery_id">{opts}</select>
              </div>
              <button class="btn btn-primary" type="submit">Apri</button>
            </form>
            """

    return HTMLResponse(
        page(
            title="QRFACILE · Ricerca etichette",
            subtitle="Ricerca etichette",
            body_html=f"""
            <div class="card" style="margin-top:14px">
              <h1 class="h2">Cantina non attiva</h1>
              <div class="p">{esc(text)}</div>
              <div style="margin-top:14px">{choice}</div>
              <div style="margin-top:14px"><a class="btn" href="/app/labels/search">Torna all'elenco etichette</a></div>
            </div>
            """,
            actions_html=top_actions(("/app/dashboard", "Dashboard"), ("/logout", "Esci")),
            user_email=user.get("email", ""),
            role=role,
            credits=None,
        ),
        status_code=403,
    )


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


def _worker_badge_html(r: dict, role: str) -> str:
    assigned_count = int(r.get("assigned_count") or 0)
    # Degli inviti si parla solo a chi li manda: a chi lavora qui rivelerebbero altri studi.
    pending_count = int(r.get("pending_invite_count") or 0) if role in ("winery", "admin") else 0
    names = (r.get("assigned_studio_names") or "").strip()
    note = ""

    if assigned_count > 0:
        tone = "assigned"
        label = f"Assegnata a: {names}" if names else "Studio o collaboratore"
        note = "<small>C’è un invito in attesa.</small>" if pending_count > 0 else ""
    elif pending_count > 0:
        tone = "pending"
        label = "Invito in attesa"
    else:
        tone = "self"
        label = "Gestisco io"

    label_id = int(r["label_id"])
    action = ""
    if role in ("winery", "admin"):
        action = f'<a class="labelManagementAction" href="/app/label/{label_id}/acl">Cambia gestione</a>'

    return f"""
    <div class="labelManagement labelManagement-{tone}">
      <span>Gestione:</span>
      <b>{esc(label)}</b>
      {note}
      {action}
    </div>
    """


def _nothing_to_download_html(rows: list[dict]) -> str:
    """Why there are no download buttons. Without the permission only the permission is mentioned, as in the files."""
    if not rows:
        return ""
    notes = ["Nessun QR da scaricare in questi risultati."]
    without_page = sum(1 for r in rows if r["downloadable"])
    if without_page:
        notes.append(f"Etichette senza un QR collegato a una pagina: {without_page}.")
    if without_page < len(rows):
        notes.append(EXPORT_NOTE)
    return f'<div class="card" style="margin-top:14px"><div class="p">{esc(" ".join(notes))}</div></div>'


def _downloads_html(rows: list[dict]) -> str:
    """PDF and ZIP of the listed labels. The two routes check every permission again."""
    ready = [int(r["label_id"]) for r in rows if r["downloadable"] and r["qr_opens"]]
    if not ready:
        return _nothing_to_download_html(rows)
    # The others only fill the free places of the ZIP, so that its note explains why they are missing.
    others = [int(r["label_id"]) for r in rows if not (r["downloadable"] and r["qr_opens"])]
    pdf_ids = ",".join(map(str, ready + others))
    zip_ids = ",".join(map(str, ready + others[:max(0, ZIP_LIMIT - len(ready))]))
    notes = [f"Etichette scaricabili: {len(ready)} su {len(rows)}."]
    if any(not r["downloadable"] for r in rows):
        notes.append(EXPORT_NOTE)
    if len(ready) > ZIP_LIMIT:
        notes.append(f"Lo ZIP contiene al massimo {ZIP_LIMIT} etichette: per le altre cerca un vino o un lotto e scaricalo di nuovo.")
    if len(rows) >= SEARCH_LIMIT:
        notes.append(f"Qui ci sono al massimo {SEARCH_LIMIT} etichette: se ne mancano, cerca un vino o un lotto.")
    return f"""
    <div class="card" style="margin-top:14px">
      <h2 class="h2">Scarica i QR di questi risultati</h2>
      <div class="p">{esc(' '.join(notes))}</div>
      <div style="margin-top:12px;display:flex;gap:10px;flex-wrap:wrap">
        <a class="btn btn-primary" href="/app/labels/printpack.pdf?ids={pdf_ids}">Prepara il PDF di stampa</a>
        <a class="btn" href="/app/labels/export-zip?ids={zip_ids}">Scarica lo ZIP dei QR</a>
      </div>
    </div>
    """


@router.get("/app/labels/search", response_class=HTMLResponse)
def labels_search(request: Request, q: str = "", f: str = "all", winery_id: int = 0, work: str = "all"):
    user = require_any_role(request, ("winery", "studio", "admin"))
    role = (user.get("role") or "").lower().strip()
    uid = int(user["id"])

    with pg() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            allowed = _allowed_wineries(cur, user)
            wid = int(winery_id or 0)

            # Uno studio senza altre cantine deve comunque sapere perché.
            if wid and wid not in allowed and (allowed or role == "studio"):
                if _had_access(cur, user, role, wid):
                    return _inactive_winery_page(cur, user, role, allowed)

            if not allowed:
                if role == "admin":
                    return HTMLResponse(page(
                        title="QRFACILE · Ricerca etichette",
                        subtitle="Ricerca etichette",
                        body_html="""
                        <div class="card" style="margin-top:14px">
                          <div class="h2">Seleziona una cantina</div>
                          <div class="p">Come admin lavori in contesto cantina. Vai su Admin e imposta prima la cantina attiva.</div>
                          <div style="margin-top:14px">
                            <a class="btn btn-primary" href="/admin">Apri Admin</a>
                          </div>
                        </div>
                        """,
                        actions_html=top_actions(("/admin", "Admin"), ("/logout", "Esci")),
                        user_email=user.get("email", ""),
                        role=role,
                        credits=None,
                    ))
                return HTMLResponse(page(
                    title="QRFACILE · Ricerca etichette",
                    subtitle="Ricerca etichette",
                    body_html="""
                    <div class="card" style="margin-top:14px">
                      <div class="h2">Nessuna cantina disponibile</div>
                      <div class="p">Non risultano cantine accessibili con il tuo account.</div>
                    </div>
                    """,
                    actions_html=top_actions(("/app/dashboard", "Dashboard"), ("/logout", "Esci")),
                    user_email=user.get("email", ""),
                    role=role,
                    credits=None,
                ))

            if wid and wid not in allowed:
                raise HTTPException(403, "Cantina non autorizzata")

            if role == "admin":
                # admin lavora solo sulla cantina attiva
                wid = allowed[0]

            cur.execute(
                """
                SELECT id, name
                FROM wineries
                WHERE id = ANY(%s)
                ORDER BY lower(name)
                """,
                (allowed,),
            )
            wineries = cur.fetchall() or []

            where = []
            params = []
            work = (work or "all").strip().lower()
            # Per uno studio il filtro direbbe se sull'etichetta lavorano o sono invitati altri.
            if role == "studio" or work not in ("all", "self", "assigned", "pending"):
                work = "all"

            # scope base per ruolo
            if role == "studio":
                where.append("""
                    wl.id IN (
                        SELECT lc.wine_label_id
                        FROM label_collaborators lc
                        WHERE lc.collaborator_user_id=%s
                          AND lc.active=TRUE
                          AND lc.can_view=TRUE
                    )
                """)
                params.append(uid)

                where.append("wl.winery_id = ANY(%s)")
                params.append(allowed)

            else:
                where.append("wl.winery_id = ANY(%s)")
                params.append(allowed)

            if wid:
                where.append("wl.winery_id=%s")
                params.append(wid)

            if f == "draft":
                where.append("wl.public_enabled=FALSE")
            elif f == "active":
                where.append("wl.public_enabled=TRUE")

            assigned_exists = """
                EXISTS (
                    SELECT 1
                    FROM label_collaborators lc_w
                    WHERE lc_w.wine_label_id = wl.id
                      AND lc_w.active = TRUE
                      AND lc_w.can_view = TRUE
                )
            """

            invite_cols = set() if role == "studio" else _columns(cur, "invites")
            only_studio_id = uid if role == "studio" else None
            has_pending = {"invite_type", "wine_id", "label_id", "status"} <= invite_cols
            pending_select = "0::int AS pending_invite_count"
            pending_join = ""
            pending_exists = "FALSE"
            if has_pending:
                pending_select = "COALESCE(pinv.pending_invite_count, 0) AS pending_invite_count"
                pending_join = """
              LEFT JOIN LATERAL (
                SELECT COUNT(*)::int AS pending_invite_count
                FROM invites i
                WHERE i.winery_id = wl.winery_id AND i.status = 'pending' AND i.expires_at > now()
                      AND ((i.invite_type = 'wine' AND i.wine_id = wl.wine_id) OR (i.invite_type = 'label' AND i.label_id = wl.id))
              ) pinv ON TRUE
                """
                pending_exists = """
                EXISTS (
                    SELECT 1
                    FROM invites i
                    WHERE i.winery_id = wl.winery_id AND i.status = 'pending' AND i.expires_at > now()
                      AND ((i.invite_type = 'wine' AND i.wine_id = wl.wine_id) OR (i.invite_type = 'label' AND i.label_id = wl.id))
                )
                """

            if work == "assigned":
                where.append(assigned_exists)
            elif work == "pending":
                where.append(pending_exists)
            elif work == "self":
                where.append(f"NOT {assigned_exists} AND NOT {pending_exists}")

            qq = (q or "").strip()
            if qq:
                where.append("""
                    (
                        lower(qw.wine_name) LIKE %s
                        OR lower(COALESCE(qw.lot,'')) LIKE %s
                        OR lower(COALESCE(wl.lot_override,'')) LIKE %s
                        OR lower(w.name) LIKE %s
                        OR lower(COALESCE(wl.title_override,'')) LIKE %s
                    )
                """)
                like = f"%{qq.lower()}%"
                params.extend([like] * 5)

            sql = f"""
              SELECT
                 wl.id AS label_id,
                 wl.public_enabled,
                 wl.label_type,
                 wl.language,
                 wl.updated_at,
                 wl.title_override,
                 qw.id AS wine_id,
                 qw.wine_name,
                 qw.vintage,
                 COALESCE(NULLIF(wl.lot_override, ''), qw.lot) AS lot,
                 COALESCE(qi.slug, '') <> '' AND qi.id = qw.qr_item_id AS qr_opens,
                 (%s::bigint IS NULL OR EXISTS (
                    SELECT 1
                    FROM label_collaborators lc_d
                    WHERE lc_d.wine_label_id = wl.id
                      AND lc_d.collaborator_user_id = %s::bigint
                      AND lc_d.active = TRUE
                      AND lc_d.can_view = TRUE
                      AND lc_d.can_export = TRUE
                 )) AS downloadable,
                 w.id AS winery_id,
                 w.name AS winery_name,
                 COALESCE(lca.assigned_count, 0) AS assigned_count,
                 COALESCE(lca.assigned_studio_names, '') AS assigned_studio_names,
                 {pending_select}
              FROM wine_labels wl
              JOIN qr_wines qw ON qw.id = wl.wine_id
              JOIN wineries w ON w.id = wl.winery_id
              LEFT JOIN qr_items qi ON qi.id = wl.qr_item_id
              LEFT JOIN LATERAL (
                SELECT
                  COUNT(*)::int AS assigned_count,
                  STRING_AGG(DISTINCT COALESCE(NULLIF(s.company_name, ''), u.email), ', ') AS assigned_studio_names
                FROM label_collaborators lc
                JOIN users u ON u.id = lc.collaborator_user_id
                LEFT JOIN studios s ON s.user_id = u.id
                WHERE lc.wine_label_id = wl.id
                  AND lc.active=TRUE
                  AND lc.can_view=TRUE
                  AND (%s::bigint IS NULL OR lc.collaborator_user_id=%s::bigint)
              ) lca ON TRUE
              {pending_join}
              WHERE {" AND ".join(where)}
              ORDER BY wl.updated_at DESC, wl.id DESC
              LIMIT {SEARCH_LIMIT}
            """
            cur.execute(sql, ([only_studio_id] * 4 + params))
            rows = cur.fetchall() or []

    # dropdown cantine
    if role == "admin":
        opts = [
            f"<option value='{int(w['id'])}' selected>{esc(w['name'])}</option>"
            for w in wineries
        ]
    else:
        opts = ["<option value='0'>Tutte le cantine</option>"] + [
            f"<option value='{int(w['id'])}' {'selected' if int(w['id']) == int(winery_id or 0) else ''}>{esc(w['name'])}</option>"
            for w in wineries
        ]

    # Le impostazioni della cantina si aprono solo a cantina e admin.
    studios_link = (("/app/winery/settings", "Studi"),) if role in ("winery", "admin") else ()
    actions = top_actions(
        ("/app/dashboard", "Dashboard"),
        *studios_link,
        ("/logout", "Esci"),
    )

    if role == "studio":
        actions += " " + top_actions(("/studio", "Studio"))
    if role == "admin":
        actions += " " + top_actions(("/admin", "Admin"))

    work_filter_html = "" if role == "studio" else f"""
        <div style="min-width:210px">
          <label>Chi lavora</label>
          <select aria-label="Chi lavora" name="work">
            <option value="all" {'selected' if work=='all' else ''}>Tutte</option>
            <option value="self" {'selected' if work=='self' else ''}>Gestisco io</option>
            <option value="assigned" {'selected' if work=='assigned' else ''}>Studio o collaboratore</option>
            <option value="pending" {'selected' if work=='pending' else ''}>Invito in attesa</option>
          </select>
        </div>
    """

    filters = f"""
    <form method="get" action="/app/labels/search" class="card" style="margin-top:14px">
      <div class="row" style="gap:10px;flex-wrap:wrap;align-items:flex-end">
        <div style="min-width:220px;flex:1">
          <label>Cerca</label>
          <input aria-label="Cerca" class="input" name="q" value="{esc(q)}" placeholder="vino, lotto, cantina, titolo">
        </div>

        <div style="min-width:220px">
          <label>Cantina</label>
          <select aria-label="Cantina" name="winery_id" {"disabled" if role == "admin" else ""}>
            {''.join(opts)}
          </select>
          {f"<input type='hidden' name='winery_id' value='{int(wid or 0)}'>" if role == 'admin' else ""}
        </div>

        <div style="min-width:180px">
          <label>Stato</label>
          <select aria-label="Stato" name="f">
            <option value="all" {'selected' if f=='all' else ''}>Tutte</option>
            <option value="draft" {'selected' if f=='draft' else ''}>Bozze</option>
            <option value="active" {'selected' if f=='active' else ''}>Pubblicate</option>
          </select>
        </div>

        {work_filter_html}

        <button class="btn btn-primary" type="submit">Cerca</button>
      </div>
    </form>
    """

    def row_card(r: dict) -> str:
        label_id = int(r["label_id"])
        wine_id = int(r["wine_id"])
        wine_name = r.get("wine_name") or "-"
        lot = r.get("lot") or ""
        winery_name = r.get("winery_name") or "-"
        title_override = r.get("title_override") or ""
        label_type = r.get("label_type") or ""
        language = r.get("language") or ""
        pub = bool(r.get("public_enabled"))
        state_pill = "pill pill-green" if pub else "pill pill-muted"
        st = "PUBBLICA" if pub else "BOZZA"
        worker_html = _worker_badge_html(r, role)

        meta_parts = [winery_name]
        if lot:
            meta_parts.append(f"Lotto: {lot}")
        if label_type:
            meta_parts.append(f"Etichetta: {label_type_name(label_type).lower()}")
        if language:
            meta_parts.append(language_words(language))
        if title_override:
            meta_parts.append(title_override)

        return f"""
        <div class="card" style="margin-top:12px">
          <div style="display:flex;justify-content:space-between;gap:14px;align-items:flex-start;flex-wrap:wrap">
            <div class="left" style="min-width:0;flex:1 1 240px;overflow-wrap:anywhere">
              <div class="title" style="font-weight:950">{esc(wine_name)} <span class="{state_pill}">{st}</span></div>
              <div class="meta" style="margin-top:6px;color:var(--muted)">{esc(' · '.join(meta_parts))}</div>
              {worker_html}
            </div>
            <div class="actions labelActions" style="display:flex;gap:10px;flex-wrap:wrap">
              <a class="btn" href="/app/wine/{wine_id}">Apri vino</a>
              <a class="btn btn-primary" href="/app/label/{label_id}">Apri etichetta</a>
            </div>
          </div>
        </div>
        """

    cards = "".join(row_card(r) for r in rows) if rows else """
    <div class="card" style="margin-top:12px">
      <div class="h2">Nessun risultato</div>
      <div class="p">Prova a cambiare filtri o ricerca.</div>
    </div>
    """

    intro = "Filtra per cantina e cerca per vino, lotto o titolo."
    if role == "studio":
        intro = "Vedi solo le etichette assegnate al tuo studio."
    elif role == "admin":
        intro = "Stai lavorando nel contesto della cantina attiva."

    body = f"""
    <div class="h1" style="margin-top:14px">Ricerca etichette</div>
    <div class="p">{esc(intro)}</div>

    {filters}

    {_downloads_html(rows)}

    <div style="margin-top:14px;display:flex;flex-direction:column;gap:12px">
      {cards}
    </div>

    <style>
      .labelManagement {{
        margin-top:10px;
        display:flex;
        flex-wrap:wrap;
        align-items:center;
        gap:8px;
      }}
      @media(max-width:560px){{
        .labelActions{{ width:100%; }}
      }}
      .labelManagement > span {{
        color:#64748b;
        font-weight:900;
      }}
      .labelManagement b,
      .labelManagementAction {{
        display:inline-flex;
        align-items:center;
        max-width:220px;
        padding:5px 9px;
        border-radius:999px;
        background:rgba(248,250,252,.92);
        color:#0f172a;
        font-weight:950;
        white-space:nowrap;
        overflow:hidden;
        text-overflow:ellipsis;
        cursor:pointer;
        list-style:none;
      }}
      .labelManagement-assigned b {{
        background:rgba(236,253,245,.88);
        color:#0f766e;
      }}
      .labelManagement-pending b {{
        background:rgba(255,251,235,.92);
        color:#92400e;
      }}
      .labelManagementAction {{
        background:white;
        box-shadow:inset 0 0 0 1px rgba(2,8,23,.08);
      }}
    </style>
    """

    return HTMLResponse(page(
        title="QRFACILE · Ricerca etichette",
        subtitle="Ricerca etichette",
        body_html=body,
        actions_html=actions,
        user_email=user.get("email", ""),
        role=role,
        credits=None,
    ))


@router.get("/app/labels/export-zip")
def labels_export_zip(request: Request, ids: str = ""):
    """
    Export ZIP QR di più etichette.
    Per ora mantenuto semplice e sicuro:
    - winery/admin: possono esportare solo etichette nel loro scope
    - studio: solo etichette assegnate e con permesso di scaricare
    """
    user = require_any_role(request, ("winery", "studio", "admin"))
    role = (user.get("role") or "").lower().strip()
    uid = int(user["id"])

    raw_ids = [x.strip() for x in (ids or "").split(",") if x.strip()]
    try:
        requested = list(dict.fromkeys(int(x) for x in raw_ids))
    except Exception:
        raise HTTPException(400, "IDs non validi")

    label_ids = requested[:ZIP_LIMIT]
    if not label_ids:
        raise HTTPException(400, "Nessuna etichetta selezionata")

    with pg() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            allowed = _allowed_wineries(cur, user)
            if not allowed:
                raise HTTPException(403, "Forbidden")

            if role == "studio":
                cur.execute(
                    """
                    SELECT wl.id, qi.slug, qw.wine_name, COALESCE(qi.id = qw.qr_item_id, FALSE) AS opens,
                           COALESCE(lc.can_export, FALSE) AS downloadable
                    FROM wine_labels wl
                    LEFT JOIN qr_items qi ON qi.id = wl.qr_item_id
                    JOIN qr_wines qw ON qw.id = wl.wine_id
                    JOIN label_collaborators lc ON lc.wine_label_id = wl.id
                    WHERE wl.id = ANY(%s)
                      AND wl.winery_id = ANY(%s)
                      AND lc.collaborator_user_id=%s
                      AND lc.active=TRUE
                      AND lc.can_view=TRUE
                    ORDER BY wl.id
                    """,
                    (label_ids, allowed, uid),
                )
            else:
                cur.execute(
                    """
                    SELECT wl.id, qi.slug, qw.wine_name, COALESCE(qi.id = qw.qr_item_id, FALSE) AS opens,
                           TRUE AS downloadable
                    FROM wine_labels wl
                    LEFT JOIN qr_items qi ON qi.id = wl.qr_item_id
                    JOIN qr_wines qw ON qw.id = wl.wine_id
                    WHERE wl.id = ANY(%s)
                      AND wl.winery_id = ANY(%s)
                    ORDER BY wl.id
                    """,
                    (label_ids, allowed),
                )

            seen = cur.fetchall() or []

    no_permission = [r for r in seen if not r["downloadable"]]
    rows = [r for r in seen if r["downloadable"]]
    # One answer for labels that do not exist and labels of others: it must not tell them apart.
    not_found = len(label_ids) - len(seen)
    over_limit = len(requested) - len(label_ids)
    # /e/{slug} finds its page through qr_wines.qr_item_id: other codes are not printed.
    without_qr = [r for r in rows if not (r.get("slug") or "").strip()]
    not_opening = [r for r in rows if (r.get("slug") or "").strip() and not r["opens"]]
    printable = [r for r in rows if (r.get("slug") or "").strip() and r["opens"]]
    reasons = skipped_reasons(len(without_qr), len(not_opening), no_permission=len(no_permission),
                              over_limit=over_limit, limit=ZIP_LIMIT)
    if over_limit:
        reasons.append("Per averle, apri la ricerca etichette, scrivi il nome del vino o il lotto e scarica di nuovo lo ZIP: "
                       "sarà più piccolo. Ripeti per gli altri")
    if not_found:
        reasons.append(f"Etichette non trovate tra quelle che puoi vedere: {not_found}")
    skipped = len(seen) - len(printable) + not_found + over_limit
    if not printable:
        raise HTTPException(404, nothing_to_print("Nessun QR da scaricare", reasons))

    mem = io.BytesIO()
    with zipfile.ZipFile(mem, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
        for r in printable:
            slug = r["slug"].strip()
            wine_name = _sanitize_filename(r.get("wine_name") or f"label_{r['id']}")
            url = _qr_url(request, slug)
            zf.writestr(f"{wine_name}_{int(r['id'])}.png", _qr_png(url))
        if reasons:
            lines = [f"- etichetta {int(r['id'])}, {r.get('wine_name') or ''}: {why}"
                     for group, why in ((no_permission, "manca il permesso di scaricare"),
                                        (without_qr, "senza QR"), (not_opening, "il QR non apre nessuna pagina"))
                     for r in group]
            zf.writestr("LEGGIMI-QR-saltati.txt", "\n".join(["Etichette non incluse in questo file.", *reasons, "", *lines, ""]))

    mem.seek(0)
    return StreamingResponse(
        mem,
        media_type="application/zip",
        headers={"Content-Disposition": 'attachment; filename="labels_qr_bundle.zip"', "X-QR-Saltati": str(skipped)},
    )
