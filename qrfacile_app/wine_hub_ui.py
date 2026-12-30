from datetime import datetime, timezone
from urllib.parse import quote_plus

from fastapi import APIRouter, Request, Form, HTTPException
from fastapi.responses import HTMLResponse, RedirectResponse
from psycopg import Rollback
from psycopg.rows import dict_row

from qrfacile_app.db import pg
from qrfacile_app.audit_core import write_audit_event
from qrfacile_app.auth_core import require_any_role
from qrfacile_app.csrf_core import csrf_input, require_csrf_or_same_origin
from qrfacile_app.ui_shell import page, top_actions, pill, esc
from qrfacile_app.g5_persona import ADMIN_CHOOSE
from qrfacile_app.g6_parole import (
    ADD_LABEL_HINT, LABEL_ASSIGNED, MANAGED_BY_WINERY, NOT_ASSIGNED, label_type_name, language_words,
)
from qrfacile_app.guided_flow import (
    NAME_LABEL,
    STEPS,
    completion_from_missing,
    mandatory_missing,
    publication_problems,
    render_guided_stepper,
    step_links,
    without_problems,
)
from qrfacile_app.premium_ui import _require_label_assignment
from qrfacile_app.publish_routes import _publication_missing_fields
from qrfacile_app.services.collaboration_access import (
    EXPORT_NOTE, require_studio_wine_assignment, studio_exportable_wines,
)
from qrfacile_app.services.storage import versioned_upload_url
from qrfacile_app.services.wine_compliance_explainability import run_explainable_wine_compliance
from qrfacile_app.wine_compliance_engine_ui import _load_payload, italian_datetime
from qrfacile_app.wine_flow_ui import _can_edit

router = APIRouter()


def _fmt_ts(ts: int | None) -> str:
    if not ts:
        return "-"
    try:
        return italian_datetime(datetime.fromtimestamp(int(ts), timezone.utc))
    except Exception:
        return "-"


def _public_url(app_base: str, slug: str) -> str:
    base = (app_base or "").rstrip("/")
    return f"{base}/e/{slug}" if base and slug else ""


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


def _admin_active_winery_id(cur, user_id: int) -> int | None:
    cur.execute(
        "SELECT admin_active_winery_id FROM users WHERE id=%s LIMIT 1",
        (int(user_id),),
    )
    r = cur.fetchone() or {}
    wid = r.get("admin_active_winery_id")
    return int(wid) if wid else None


def _load_wine(cur, wine_id: int) -> dict:
    cur.execute(
        """
        SELECT
          qw.id AS wine_id,
          qw.winery_id,
          qw.qr_item_id,
          qw.wine_name,
          qw.vintage,
          qw.lot,
          qw.updated_at,
          qi.slug,
          qi.status AS qr_status,
          w.name AS winery_name,
          w.owner_user_id
        FROM qr_wines qw
        JOIN qr_items qi ON qi.id = qw.qr_item_id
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


def _studio_can_access_wine(cur, studio_user_id: int, wine_id: int) -> bool:
    cur.execute(
        """
        SELECT 1
        FROM wine_labels wl
        JOIN label_collaborators lc ON lc.wine_label_id=wl.id
        JOIN studio_clients sc
          ON sc.studio_user_id=lc.collaborator_user_id
         AND sc.winery_id=wl.winery_id
        WHERE wl.wine_id=%s
          AND lc.collaborator_user_id=%s
          AND lc.active=TRUE AND lc.can_view=TRUE AND sc.can_view=TRUE
        LIMIT 1
        """,
        (int(wine_id), int(studio_user_id)),
    )
    if cur.fetchone():
        return True
    # A new wine has no labels yet: same rule as its data and photo pages.
    try:
        require_studio_wine_assignment({"id": int(studio_user_id), "role": "studio"}, int(wine_id), "view")
    except HTTPException:
        return False
    return True


def _studio_can_add_label(cur, user: dict, wine: dict) -> bool:
    """The same two checks made when the new label is saved."""
    cur.execute(
        """
        SELECT 1 FROM studio_clients /* security-review: selection-only */
        WHERE winery_id=%s AND studio_user_id=%s AND can_view=TRUE AND can_create=TRUE
        LIMIT 1
        """,
        (int(wine["winery_id"]), int(user["id"])),
    )
    if not cur.fetchone():
        return False
    try:
        _require_label_assignment(cur, user, int(wine["wine_id"]))
    except HTTPException:
        return False
    return True


def _wine_assets(cur, wine_id: int) -> dict:
    cur.execute(
        """
        SELECT kind, img_thumb, img_optimized, img_original, updated_at
        FROM wine_assets
        WHERE wine_id=%s
        """,
        (int(wine_id),),
    )
    return {r["kind"]: r for r in (cur.fetchall() or [])}


def _workflow_snapshot(wine: dict, assets: dict, published: bool, missing_fields: list[str], report: dict) -> dict:
    """State of the lot, decided by the same two checks of the publish route."""
    problems = publication_problems(report, missing_fields)
    completed = completion_from_missing(
        wine_name=str(wine.get("wine_name") or ""),
        lot=str(wine.get("lot") or ""),
        has_front_image=bool(assets.get("front")),
        missing=missing_fields,
        published=published,
    )
    completed = without_problems(completed, problems)
    missing = [label for key, label in (("wine", NAME_LABEL), ("images", "immagine fronte")) if key not in completed]
    missing += [name.lower() for name in mandatory_missing([p for p in problems if p["step"] != "wine"])]
    publishable = not missing
    percent = round(len(completed) / len(STEPS) * 100)
    state = "Pubblicata" if published else ("Pronta per la pubblicazione" if publishable else ("In compilazione" if completed else "Bozza"))
    # The name of the wine has no page of its own: the final check says what to do.
    next_step = next((key for key, _label in STEPS if key != "wine" and key not in completed), "review")
    return {"completed": completed, "missing": missing, "publishable": publishable, "percent": percent, "state": state, "next_step": next_step}


# Righe mostrate nell'elenco della scheda: lo stato della gestione conta comunque tutte le etichette.
LABELS_SHOWN = 80


def _labels_for_wine(cur, wine_id: int, role: str, user_id: int) -> list[dict]:
    """
    winery/admin: tutte le etichette del vino
    studio: solo etichette assegnate allo studio
    """
    if role == "studio":
        cur.execute(
            """
            SELECT
              wl.id AS label_id,
              wl.label_type,
              wl.language,
              wl.lot_override,
              wl.title_override,
              wl.public_enabled,
              wl.updated_at,
              qi.slug AS label_slug
            FROM label_collaborators lc
            JOIN wine_labels wl ON wl.id = lc.wine_label_id
            JOIN qr_items qi ON qi.id = wl.qr_item_id
            WHERE wl.wine_id=%s
              AND lc.collaborator_user_id=%s
              AND lc.active=TRUE
              AND lc.can_view=TRUE
            ORDER BY wl.id DESC
            """,
            (int(wine_id), int(user_id)),
        )
        return cur.fetchall() or []

    cur.execute(
        """
        SELECT
          wl.id AS label_id,
          wl.label_type,
          wl.language,
          wl.lot_override,
          wl.title_override,
          wl.public_enabled,
          wl.updated_at,
          qi.slug AS label_slug
        FROM wine_labels wl
        JOIN qr_items qi ON qi.id = wl.qr_item_id
        WHERE wl.wine_id=%s
        ORDER BY wl.id DESC
        """,
        (int(wine_id),),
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


def _label_management_map(cur, label_ids: list[int], only_studio_id: int | None = None) -> dict[int, dict]:
    """Who works on each label. A studio passes its own id and sees only itself."""
    if not label_ids:
        return {}

    out = {int(label_id): {"assigned": "", "active_studio_user_id": 0} for label_id in label_ids}

    cur.execute(
        """
        SELECT
          lc.wine_label_id AS label_id,
          STRING_AGG(DISTINCT COALESCE(NULLIF(s.company_name, ''), u.email), ', ') AS studio_names,
          MIN(lc.collaborator_user_id)::int AS active_studio_user_id
        FROM label_collaborators lc
        JOIN users u ON u.id = lc.collaborator_user_id
        LEFT JOIN studios s ON s.user_id = u.id
        WHERE lc.wine_label_id = ANY(%s)
          AND lc.active=TRUE
          AND lc.can_view=TRUE
          AND (%s::int IS NULL OR lc.collaborator_user_id=%s::int)
        GROUP BY lc.wine_label_id
        """,
        (label_ids, only_studio_id, only_studio_id),
    )
    for row in cur.fetchall() or []:
        out[int(row["label_id"])]["assigned"] = (row.get("studio_names") or "").strip()
        out[int(row["label_id"])]["active_studio_user_id"] = int(row.get("active_studio_user_id") or 0)

    return out


def _waiting_invitations(cur, wine: dict) -> list[dict]:
    """Inviti in attesa per questo vino o per una sua etichetta: è la regola di cruscotto, ricerca e scheda dell'etichetta.

    Solo per cantina e admin: a chi lavora qui rivelerebbero altri studi.
    """
    if not {"invite_type", "label_id", "wine_id", "status", "expires_at"} <= _columns(cur, "invites"):
        return []
    cur.execute(
        """
        SELECT i.invite_type, i.label_id
        FROM invites i
        WHERE i.winery_id=%(winery)s AND i.status='pending' AND i.expires_at > now()
          AND ((i.invite_type='wine' AND i.wine_id=%(wine)s)
               OR (i.invite_type='label' AND i.label_id IN (SELECT id FROM wine_labels WHERE wine_id=%(wine)s)))
        """,
        {"wine": int(wine["wine_id"]), "winery": int(wine["winery_id"])},
    )
    return cur.fetchall() or []


def _connected_studios(cur, winery_id: int) -> list[dict]:
    cur.execute(
        """
        SELECT
          u.id AS studio_user_id,
          u.email,
          COALESCE(s.company_name, '') AS company_name
        FROM studio_clients sc /* security-review: selection-only */
        JOIN users u ON u.id = sc.studio_user_id
        LEFT JOIN studios s ON s.user_id = u.id
        WHERE sc.winery_id=%s
          AND lower(u.role) IN ('studio', 'collaborator')
          AND sc.can_view=TRUE
        ORDER BY lower(COALESCE(NULLIF(s.company_name, ''), u.email))
        """,
        (int(winery_id),),
    )
    return cur.fetchall() or []


def _wine_management_active_id(management: dict[int, dict]) -> int:
    active_ids = {
        int(info.get("active_studio_user_id") or 0)
        for info in management.values()
        if int(info.get("active_studio_user_id") or 0) > 0
    }
    if management and len(active_ids) == 1 and all(int(info.get("active_studio_user_id") or 0) in active_ids for info in management.values()):
        return active_ids.pop()
    return 0


def _management_picker(wine_id: int, active_studio_user_id: int, studios: list[dict], return_to: str, can_invite: bool) -> str:
    options = [f"<option value='self' {'selected' if active_studio_user_id <= 0 else ''}>Gestisco io</option>"]
    for studio in studios:
        sid = int(studio["studio_user_id"])
        studio_name = (studio.get("company_name") or studio.get("email") or f"Studio {sid}").strip()
        selected = "selected" if sid == active_studio_user_id else ""
        options.append(f"<option value='studio:{sid}' {selected}>{esc(studio_name)}</option>")
    if can_invite:
        options.append("<option value='invite'>+ Invita nuovo Studio</option>")

    return f"""
    <form method="post" action="/app/wine/{int(wine_id)}/management/set" class="wineHubManagementPicker">
      <input type="hidden" name="return_to" value="{esc(return_to)}">
      <label>Gestione grafica</label>
      <select aria-label="Gestione grafica" name="management_value">
        {''.join(options)}
      </select>
      <button class="btn" type="submit">Salva</button>
    </form>
    """


def _management_section(labels: list[dict], management: dict[int, dict], role: str, wine_id: int, studios: list[dict],
                        can_add: bool = False, invitations: list[dict] | None = None) -> str:
    main_picker = ""
    invited = (invitations or []) if role in ("winery", "admin") else []
    active_id = _wine_management_active_id(management)
    assigned_names = sorted({str(info.get("assigned") or "").strip() for info in management.values() if info.get("assigned")})
    if active_id > 0 and len(assigned_names) == 1:
        current_status = f"🏢 Assegnato a: {esc(assigned_names[0])}"
    elif len(assigned_names) == 1:
        current_status = f"🏢 Solo alcune etichette sono affidate a: {esc(assigned_names[0])}"
    elif assigned_names:
        current_status = f"🏢 Etichette affidate a persone diverse: {esc(', '.join(assigned_names))}"
    elif invited:
        for_wine = any(i["invite_type"] == "wine" for i in invited)
        invited_labels = {i["label_id"] for i in invited}
        if for_wine or all(label["label_id"] in invited_labels for label in labels):
            current_status = "✉️ Invito in attesa: chi lo accetta apparirà qui."
        else:
            current_status = "✉️ Gestione mista: solo per alcune etichette c’è un invito in attesa."
    else:
        current_status = "👤 Gestione diretta della cantina"
    if assigned_names and invited:
        current_status += ". C’è un invito in attesa."
    if role in ("winery", "admin") and labels:
        main_picker = _management_picker(
            int(wine_id),
            active_id,
            studios,
            f"/app/wine/{int(wine_id)}#gestione-grafica",
            role == "winery",
        )

    can_choose = role in ("winery", "admin")
    intro = "Scegli chi lavora sulla grafica di questo lotto." if can_choose else "Chi lavora su questo lotto lo decide la cantina."
    if labels:
        note = "La scelta vale per tutte le etichette del lotto." if can_choose else ""
    else:
        note = "Questo lotto non ha ancora etichette."
        if can_add:
            note += " Premi «+ Etichetta» qui sopra per aggiungerne una."
    rows_html = f'<div class="wineHubManagementEmpty">{note}</div>' if note else ""

    return f"""
    <div class="card wineHubManagementCard" id="gestione-grafica">
      <div class="wineHubCardHead">
        <div>
          <div class="wineHubSmallLabel">Fronte / Retro</div>
          <div class="h2">Gestione grafica del lotto</div>
          <div class="p" style="margin-top:4px">{intro}</div>
          <div class="p" style="margin-top:8px"><b>Stato corrente:</b> {current_status}</div>
        </div>
      </div>
      {main_picker}
      <div class="wineHubManagementList">
        {rows_html}
      </div>
    </div>
    """


def _asset_card(kind: str, asset: dict | None, wine_id: int, wine_name: str = "", can_edit: bool = True) -> str:
    label = "Fronte" if kind == "front" else "Retro"
    asset = asset or {}
    thumb = (asset.get("img_thumb") or "").strip()

    if thumb:
        media = f"""
        <div class="wineHubImageBox">
          <img src="{esc(versioned_upload_url(thumb, asset.get('updated_at')))}" alt="{esc(f'{label} dell’etichetta {wine_name}'.strip())}">
        </div>
        """
    else:
        media = f"""
        <div class="wineHubImagePlaceholder">
          <div class="wineHubImageIcon">🖼️</div>
          <b>{esc(label)}</b>
          <span>Nessuna immagine caricata</span>
        </div>
        """

    return f"""
    <div class="card wineHubAssetCard">
      <div class="wineHubCardHead">
        <div>
          <div class="wineHubSmallLabel">Immagine etichetta</div>
          <div class="h2">{esc(label)}</div>
        </div>
        <a class="btn" href="/app/wine/{int(wine_id)}/images">{"Gestisci" if can_edit else "Guarda"}</a>
      </div>

      {media}
    </div>
    """


def _label_row(r: dict, role: str = "") -> str:
    label_id = int(r["label_id"])
    lt = (r.get("label_type") or "").strip()
    lang = (r.get("language") or "").strip()
    lot_override = (r.get("lot_override") or "").strip()
    title_override = (r.get("title_override") or "").strip()
    pub = bool(r.get("public_enabled"))
    slug2 = (r.get("label_slug") or "").strip()

    status = "Pubblica" if pub else "Bozza"
    status_badge = pill(status, "green" if pub else "muted")

    meta_parts = []
    if lt:
        meta_parts.append(label_type_name(lt))
    if lang:
        meta_parts.append(language_words(lang))
    if lot_override:
        meta_parts.append(f"Lotto: {lot_override}")
    if title_override:
        meta_parts.append(title_override)

    meta = " · ".join(meta_parts) if meta_parts else "Etichetta senza dettagli aggiuntivi"

    public_btn = ""
    if pub and slug2:
        public_btn = f"""
        <a class="btn" href="/e/{esc(slug2)}" target="_blank">
          Vedi etichetta pubblica
        </a>
        """

    return f"""
    <div class="wineHubLabelRow">
      <div>
        <div class="wineHubLabelTitle">
          Etichetta #{label_id}
          {status_badge}
        </div>
        <div class="wineHubLabelMeta">{esc(meta)}</div>
      </div>

      <div class="wineHubLabelActions">
        <a class="btn" href="/app/label/{label_id}">Apri</a>
        {public_btn}
      </div>
    </div>
    """


def _safe_return_to(return_to: str, wine_id: int) -> str:
    return_to = (return_to or "").strip()
    if return_to.startswith("/app/") and not return_to.startswith("//"):
        return return_to
    return f"/app/wine/{int(wine_id)}#gestione-grafica"


# «Gestisco io» quando sul lotto c'è ancora qualcuno, oppure un invito che può farlo entrare.
_WAITING_INVITE = ("un invito in attesa: chi lo accetta avrà accesso a questo lotto. "
                   "Se non serve più, chi l’ha mandato può revocarlo dal Centro inviti.")
_STILL_ASSIGNED = ("Fatto, ma qualche etichetta è ancora affidata a uno studio o collaboratore: il nome è in «Gestione grafica del lotto». "
                   "Per toglierlo scegli di nuovo «Gestisco io» e premi «Salva»; se resta, scrivi all’Assistenza.")
_SELF_MANAGED = {  # (qualcuno ancora affidato, invito in attesa)
    (False, False): MANAGED_BY_WINERY,
    (False, True): f"{MANAGED_BY_WINERY} C’è però {_WAITING_INVITE}",
    (True, False): _STILL_ASSIGNED,
    (True, True): f"{_STILL_ASSIGNED} C’è anche {_WAITING_INVITE}",
}

# The only messages this page shows. Senders use the code, or the exact sentence
# when the same redirect can also land on pages that print the text themselves.
_NOTICES = {
    "pubblicazione_tolta": "Il vino non è più pubblicato. I dati restano salvati.",
    "dati_completi": "I dati sono completi: puoi pubblicare normalmente.",
    "gestione_interna": MANAGED_BY_WINERY,
    "studio_assegnato": "Studio o collaboratore assegnato al lotto",
    "etichetta_assegnata": LABEL_ASSIGNED,
    "invito_accettato": "Invito accettato",
    # Older sentences, still found in links already sent.
    "Studio assegnato": LABEL_ASSIGNED,
    "Gestione interna attivata": MANAGED_BY_WINERY,
    **{text: text for text in _SELF_MANAGED.values()},
}
_LOT_ASSIGNED = _NOTICES["studio_assegnato"]
_NOT_CONNECTED = "Questo studio o collaboratore non è collegato alla cantina. Scegline un altro o invitalo di nuovo."
_BAD_CHOICE = "Scelta non valida. Scegli dall'elenco chi lavora sul lotto e premi «Salva»."
_ERRORS = {
    "studio_non_collegato": _NOT_CONNECTED,
    "scelta_non_valida": _BAD_CHOICE,
    "Studio o collaboratore non valido": _BAD_CHOICE,
    "Studio non collegato alla cantina": _NOT_CONNECTED,
    "Scelta gestione non valida": _BAD_CHOICE,
}
# Le sole frasi con cui si torna al cruscotto dopo aver scelto chi lavora sul lotto.
MANAGEMENT_NOTICES = frozenset({*_SELF_MANAGED.values(), _LOT_ASSIGNED, LABEL_ASSIGNED})
MANAGEMENT_ERRORS = frozenset({_NOT_CONNECTED, _BAD_CHOICE})


def _known_text(texts: dict[str, str], value: str, unknown: str = "") -> str:
    """Never print free text taken from the URL."""
    if not value:
        return ""
    return texts.get(value) or (value if value in texts.values() else unknown)


def _with_notice(url: str, key: str, message: str) -> str:
    base, fragment = (url or "").split("#", 1) if "#" in (url or "") else (url, "")
    sep = "&" if "?" in base else "?"
    out = f"{base}{sep}{key}={quote_plus(message)}"
    if fragment:
        out = f"{out}#{fragment}"
    return out


def _lock_wine_management(cur, wine: dict, studio_user_id: int) -> tuple[list[int], dict | None, list[int]]:
    """Ferma fino al commit ciò che l'affidamento legge: etichette del vino e collegamenti di chi le ha o le riceve.

    Restituisce le etichette, il collegamento della persona scelta e le persone che si possono toccare.
    Segue l'ordine unico scritto in services/invitations.py: vino, collegamenti, etichette per id, affidamenti.
    I blocchi su vino ed etichette sono i più leggeri che bastano: non fermano salvataggi e pubblicazione.
    Per questo un invito può essere accettato anche dopo il controllo finale: chi arriva così non è fra le
    persone restituite, non si tocca e conta come arrivato subito dopo, con i soli permessi del suo invito.
    """
    wine_id = int(wine["wine_id"])
    # Apre anche la transazione, senza la quale il blocco qui sotto non sarebbe un punto di ripristino.
    cur.execute("SELECT id FROM qr_wines WHERE id=%s FOR NO KEY UPDATE", (wine_id,))
    while True:
        with cur.connection.transaction():
            cur.execute(
                """
                SELECT sc.studio_user_id, sc.can_view, sc.can_edit, sc.can_create
                FROM studio_clients sc
                WHERE sc.winery_id=%s
                  AND (sc.studio_user_id=%s OR sc.studio_user_id IN (
                      SELECT lc.collaborator_user_id
                      FROM label_collaborators lc
                      JOIN wine_labels wl ON wl.id=lc.wine_label_id
                      WHERE wl.wine_id=%s AND lc.active=TRUE))
                ORDER BY sc.studio_user_id
                FOR SHARE OF sc
                """,
                (int(wine["winery_id"]), int(studio_user_id), wine_id),
            )
            links = {int(row["studio_user_id"]): row for row in cur.fetchall()}
            cur.execute("SELECT id FROM wine_labels WHERE wine_id=%s ORDER BY id FOR KEY SHARE", (wine_id,))
            label_ids = [int(row["id"]) for row in cur.fetchall()]
            cur.execute(
                """
                SELECT 1
                FROM label_collaborators lc
                JOIN studio_clients sc ON sc.studio_user_id=lc.collaborator_user_id AND sc.winery_id=%s
                WHERE lc.wine_label_id = ANY(%s) AND lc.active=TRUE AND NOT lc.collaborator_user_id = ANY(%s)
                LIMIT 1
                """,
                (int(wine["winery_id"]), label_ids, list(links)),
            )
            if not cur.fetchone():
                break
            # Mentre aspettavamo è arrivato un altro studio: il suo collegamento viene prima delle etichette.
            raise Rollback()
    link = links.get(int(studio_user_id))
    return label_ids, link if link and link["can_view"] else None, sorted(links)


def _assign_wine_management(cur, link: dict | None, label_ids: list[int], studio_user_id: int,
                            people: list[int]) -> str | None:
    """`link` e `people` sono il collegamento e le persone letti e bloccati da _lock_wine_management."""
    if not link:
        return _NOT_CONNECTED

    if not label_ids:
        return None

    cur.execute(
        """
        UPDATE label_collaborators
        SET active=FALSE, updated_at=now()
        WHERE wine_label_id = ANY(%s)
          AND active=TRUE
          AND collaborator_user_id = ANY(%s)
          AND collaborator_user_id<>%s
        """,
        (label_ids, people, int(studio_user_id)),
    )

    for label_id in label_ids:
        cur.execute(
            """
            INSERT INTO label_collaborators
              (wine_label_id, collaborator_user_id, role,
               can_view, can_edit, can_media, can_export, can_publish,
               commission_rate, active, created_at, updated_at)
            VALUES
              (%s,%s,'studio',TRUE,%s,%s,FALSE,FALSE,0,TRUE,now(),now())
            ON CONFLICT (wine_label_id, collaborator_user_id)
            WHERE active=TRUE
            DO UPDATE SET
              role='studio',
              can_view=TRUE,
              can_edit=EXCLUDED.can_edit,
              can_media=EXCLUDED.can_media,
              can_export=FALSE,
              can_publish=FALSE,
              commission_rate=0,
              active=TRUE,
              updated_at=now()
            """,
            (
                int(label_id),
                int(studio_user_id),
                bool(link.get("can_edit")),
                bool(link.get("can_edit") or link.get("can_create")),
            ),
        )
    return None


_STILL_ASSIGNED_SQL = """
    SELECT EXISTS (
      SELECT 1 FROM label_collaborators lc JOIN wine_labels wl ON wl.id=lc.wine_label_id
      WHERE wl.wine_id=%(wine)s AND (%(label)s::bigint IS NULL OR wl.id=%(label)s::bigint)
        AND lc.active=TRUE AND lc.can_view=TRUE
    ) AS assigned"""
_ASSIGNED_AND_INVITED_SQL = _STILL_ASSIGNED_SQL + """,
    EXISTS (
      SELECT 1 FROM invites i
      WHERE i.winery_id=%(winery)s AND i.status='pending' AND i.expires_at>now()
        AND ((i.invite_type='wine' AND i.wine_id=%(wine)s)
             OR (i.invite_type='label' AND i.label_id IN (
                 SELECT id FROM wine_labels
                 WHERE wine_id=%(wine)s AND (%(label)s::bigint IS NULL OR id=%(label)s::bigint))))
    ) AS invited"""


def _self_managed_text(cur, wine: dict, label_id: int | None = None) -> str:
    """Che cosa dire dopo «Gestisco io» sul lotto, o su una sola etichetta: allora contano solo lei e gli inviti che la riguardano.

    Si legge dopo il commit, senza blocchi: conta anche chi è arrivato nel frattempo. Affidati e inviti si leggono con una
    sola istruzione, quindi nello stesso istante: chi accetta proprio ora risulta invitato oppure già affidato, mai nessuno dei due.
    """
    with_invites = {"invite_type", "label_id", "wine_id", "status", "expires_at"} <= _columns(cur, "invites")
    cur.execute(_ASSIGNED_AND_INVITED_SQL if with_invites else _STILL_ASSIGNED_SQL,
                {"wine": int(wine["wine_id"]), "winery": int(wine["winery_id"]), "label": label_id})
    found = cur.fetchone() or {}
    return _SELF_MANAGED[bool(found.get("assigned")), bool(found.get("invited"))]


@router.post("/app/wine/{wine_id}/management/set")
def wine_management_set(
    request: Request,
    wine_id: int,
    management_value: str = Form(...),
    return_to: str = Form(""),
):
    require_csrf_or_same_origin(request)
    user = require_any_role(request, ("winery", "admin"))
    role = (user.get("role") or "").lower().strip()
    value = (management_value or "").strip().lower()

    with pg() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            wine = _load_wine(cur, int(wine_id))

            if role == "admin":
                active_wid = _admin_active_winery_id(cur, int(user["id"]))
                if not active_wid or int(active_wid) != int(wine["winery_id"]):
                    raise HTTPException(403, f"Per questo vino scegli prima la sua cantina. {ADMIN_CHOOSE}")
            elif int(user["id"]) != int(wine["owner_user_id"]):
                raise HTTPException(403, "Forbidden")

            redirect_to = _safe_return_to(return_to, int(wine_id))

            if value == "invite":
                return RedirectResponse(
                    f"/app/winery/settings?source_wine_id={int(wine_id)}#invite-studio",
                    status_code=303,
                )

            studio_user_id = 0
            if value.startswith("studio:"):
                try:
                    studio_user_id = int(value.split(":", 1)[1])
                except ValueError:
                    studio_user_id = 0

            label_ids, link, people = _lock_wine_management(cur, wine, studio_user_id)
            old_studio_ids: list[int] = []
            if label_ids:
                cur.execute(
                    """SELECT DISTINCT collaborator_user_id FROM label_collaborators
                       WHERE wine_label_id = ANY(%s) AND collaborator_user_id = ANY(%s) AND active=TRUE AND can_view=TRUE""",
                    (label_ids, people),
                )
                old_studio_ids = sorted(int(row["collaborator_user_id"]) for row in (cur.fetchall() or []))

            if value == "self":
                if label_ids:
                    cur.execute(
                        """
                        UPDATE label_collaborators
                        SET active=FALSE, updated_at=now()
                        WHERE wine_label_id = ANY(%s)
                          AND collaborator_user_id = ANY(%s)
                          AND active=TRUE
                        """,
                        (label_ids, people),
                    )
                    cur.execute(
                        """SELECT COUNT(*)::int AS active_count FROM label_collaborators
                           WHERE wine_label_id = ANY(%s) AND collaborator_user_id = ANY(%s) AND active=TRUE AND can_view=TRUE""",
                        (label_ids, people),
                    )
                    if int((cur.fetchone() or {}).get("active_count") or 0) != 0:
                        raise RuntimeError("Verifica persistenza gestione diretta del lotto fallita")
                conn.commit()
                write_audit_event(
                    action="wine_management_internal",
                    resource_type="wine",
                    resource_id=wine_id,
                    actor=user,
                    request=request,
                    metadata={"old_studio_ids": old_studio_ids, "new_studio_id": None, "label_ids": label_ids},
                )
                return RedirectResponse(
                    _with_notice(redirect_to, "msg", _self_managed_text(cur, wine)),
                    status_code=303,
                )

            if value.startswith("studio:"):
                if studio_user_id <= 0:
                    conn.rollback()
                    return RedirectResponse(
                        _with_notice(redirect_to, "err", _BAD_CHOICE),
                        status_code=303,
                    )

                err = _assign_wine_management(cur, link, label_ids, studio_user_id, people)
                if err:
                    conn.rollback()
                    return RedirectResponse(
                        _with_notice(redirect_to, "err", err),
                        status_code=303,
                    )

                if label_ids:
                    cur.execute(
                        """SELECT COUNT(DISTINCT wine_label_id)::int AS assigned_count
                           FROM label_collaborators
                           WHERE wine_label_id = ANY(%s) AND collaborator_user_id=%s
                             AND active=TRUE AND can_view=TRUE""",
                        (label_ids, int(studio_user_id)),
                    )
                    persisted = int((cur.fetchone() or {}).get("assigned_count") or 0)
                    if persisted != len(label_ids):
                        raise RuntimeError("Verifica persistenza assegnazione studio al lotto fallita")
                conn.commit()
                write_audit_event(
                    action="wine_studio_assignment_changed",
                    resource_type="wine",
                    resource_id=wine_id,
                    actor=user,
                    request=request,
                    metadata={"old_studio_ids": old_studio_ids, "new_studio_id": studio_user_id, "label_ids": label_ids},
                )
                return RedirectResponse(
                    _with_notice(redirect_to, "msg", _LOT_ASSIGNED),
                    status_code=303,
                )

            conn.rollback()
            return RedirectResponse(
                _with_notice(redirect_to, "err", _BAD_CHOICE),
                status_code=303,
            )


@router.get("/app/wine/{wine_id}", response_class=HTMLResponse)
def wine_hub(request: Request, wine_id: int, tab: str | None = None):
    """
    Riepilogo vino.

    Compat:
      - /app/wine/{id}?tab=images|compliance|export -> redirect alle pagine dedicate.
    """
    user = require_any_role(request, ("winery", "studio", "admin"))

    uid = int(user["id"])
    role = (user.get("role") or "").lower().strip()

    tab = (tab or "").strip().lower()

    balances = {"wine": 0, "generic": 0}

    with pg() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            balances = _balances(cur, uid)
            wine = _load_wine(cur, int(wine_id))

            if role == "admin":
                active_wid = _admin_active_winery_id(cur, uid)

                if not active_wid:
                    return RedirectResponse(
                        "/admin?err=Seleziona%20prima%20una%20cantina",
                        status_code=303,
                    )

                if int(active_wid) != int(wine["winery_id"]):
                    raise HTTPException(403, f"Per questo vino scegli prima la sua cantina. {ADMIN_CHOOSE}")

            elif role == "winery":
                if int(uid) != int(wine["owner_user_id"]):
                    raise HTTPException(403, "Forbidden")

            elif role == "studio":
                if not _studio_can_access_wine(cur, uid, int(wine_id)):
                    raise HTTPException(403, "Forbidden")

            if tab in ("images", "compliance", "export"):
                return RedirectResponse(f"/app/wine/{int(wine_id)}/{tab}", status_code=303)

            assets = _wine_assets(cur, int(wine_id))

            cur.execute(
                "SELECT COUNT(*)::int AS cnt FROM wine_labels WHERE wine_id=%s",
                (int(wine_id),),
            )
            labels_count = int((cur.fetchone() or {}).get("cnt") or 0)

            cur.execute(
                """
                SELECT COUNT(*)::int AS cnt
                FROM wine_labels
                WHERE wine_id=%s AND public_enabled=TRUE
                """,
                (int(wine_id),),
            )
            pub_count = int((cur.fetchone() or {}).get("cnt") or 0)

            labels = _labels_for_wine(cur, int(wine_id), role, uid)
            label_ids = [int(row["label_id"]) for row in labels]
            # Prima gli inviti, poi gli affidati: chi accetta proprio ora non sparisce da tutti e due.
            waiting = _waiting_invitations(cur, wine) if role in ("winery", "admin") else []
            management = _label_management_map(cur, label_ids, uid if role == "studio" else None)
            connected_studios = _connected_studios(cur, int(wine["winery_id"])) if role in ("winery", "admin") else []
            # The wine is published when its main QR page is active (what
            # /e/<slug>, the dashboard and the publish button use); extra
            # public labels are counted separately as "Pubbliche".
            main_published = str(wine.get("qr_status") or "").strip().lower() == "attiva"
            missing_fields = _publication_missing_fields(cur, int(wine_id))
            can_export = role != "studio" or int(wine_id) in studio_exportable_wines(cur, uid)
            can_add_label = role != "studio" or _studio_can_add_label(cur, user, wine)

    report = run_explainable_wine_compliance(_load_payload(int(wine_id), user))
    workflow = _workflow_snapshot(wine, assets, main_published, missing_fields, report)
    can_edit = _can_edit(int(wine_id), user)

    app_base = getattr(request.app.state, "app_base_url", "").rstrip("/")

    winery_name = wine.get("winery_name") or "-"
    wine_name = wine.get("wine_name") or "-"
    vintage = (wine.get("vintage") or "").strip()
    lot = (wine.get("lot") or "").strip()
    updated_at = _fmt_ts(int(wine.get("updated_at") or 0))

    slug = (wine.get("slug") or "").strip()
    pub_url = _public_url(app_base, slug) if slug else ""

    is_published = workflow["state"] == "Pubblicata"
    status_badge = pill("Pubblicato", "green") if is_published else pill("Bozza", "muted")

    actions = (
        pill(f"QR vino disponibili: {balances.get('wine', 0)}", "green") + " " +
        top_actions(
            ("/app/start", "Menu"),
            ("/app/dashboard", "Dashboard"),
            ("/app/labels/search", "Ricerca avanzata"),
            ("/logout", "Esci"),
        )
    )

    public_action = ""
    if is_published and pub_url:
        public_action = f'<a class="btn" href="{esc(pub_url)}" target="_blank" rel="noopener">Apri pagina pubblica</a>'

    can_publish = role in ("winery", "admin")
    unpublish_action = ""
    if is_published:
        main_action = f'<a class="btn btn-primary" href="/app/wine/{int(wine_id)}/export">Scarica QR</a>' if can_export else ""
        if can_publish:
            unpublish_action = f"""
            <form method="post" action="/app/wine/{int(wine_id)}/unpublish" style="display:inline"
                  onsubmit="return confirm('Togliere il vino dalla pubblicazione? Chi inquadra il QR non vedrà più i dati del vino.');">
              {csrf_input(request)}
              <button class="btn" type="submit">Togli dalla pubblicazione</button>
            </form>
            """
    elif workflow["publishable"] and can_publish:
        main_action = f"""
            <form method="post" action="/app/wine/{int(wine_id)}/publish" style="display:inline">
              {csrf_input(request)}
              <button class="btn btn-primary" type="submit">Pubblica</button>
            </form>
            """
    elif workflow["publishable"] or workflow["next_step"] == "review":
        main_action = f'<a class="btn btn-primary" href="/app/wine/{int(wine_id)}/review">Vai al controllo finale</a>'
    elif not can_edit:
        look_at, look_label = ("images", "Guarda le foto") if workflow["next_step"] == "images" else ("compliance", "Guarda i dati")
        main_action = f'<a class="btn" href="/app/wine/{int(wine_id)}/{look_at}">{look_label}</a>'
    else:
        main_action = f'<a class="btn btn-primary" href="{step_links(wine_id)[workflow["next_step"]]}">Continua compilazione</a>'

    new_label_action = ""
    if can_add_label:
        new_label_action = f"""
        <a class="btn" href="/app/new-label?wine_id={int(wine_id)}">
          + Etichetta
        </a>
        """

    front_card = _asset_card("front", assets.get("front"), int(wine_id), wine_name, can_edit)
    back_card = _asset_card("back", assets.get("back"), int(wine_id), wine_name, can_edit)

    if labels:
        labels_html = "".join(_label_row(r, role) for r in labels[:LABELS_SHOWN])
        if len(labels) > LABELS_SHOWN:
            whose = " fra quelle assegnate a te" if role == "studio" else ""
            labels_html += f'''<div class="note">Qui ci sono solo le {LABELS_SHOWN} etichette più recenti{whose}. Per le altre usa la ricerca avanzata.</div>'''
    else:
        empty_msg = f"Per aggiungerne una {ADD_LABEL_HINT}." if can_add_label else NOT_ASSIGNED

        labels_html = f"""
        <div class="card wineHubEmptyLabels">
          <div class="wineHubEmptyIcon">🏷️</div>
          <div>
            <div class="h2">Nessuna etichetta</div>
            <div class="p">{esc(empty_msg)}</div>
          </div>
        </div>
        """

    vintage_html = f"<span>Annata <b>{esc(vintage)}</b></span>" if vintage else ""
    lot_html = f"<span>Lotto <b>{esc(lot)}</b></span>" if lot else ""
    slug_html = f"<span>Codice pagina <b>{esc(slug or '-')}</b></span>"

    studio_note = ""
    if role == "studio":
        studio_note = """
        <div class="note" style="margin-top:18px">
          Qui vedi solo le etichette assegnate a te.
        </div>
        """
    if not can_export:
        studio_note += f'<div class="note" style="margin-top:12px">{EXPORT_NOTE}</div>'

    management_section = _management_section(labels, management, role, int(wine_id), connected_studios, can_add_label, waiting)

    body = f"""
    <section class="wineHubWrap">
      <div class="wineHubHero">
        <div>
          <div class="wineHubEyebrow">Scheda lotto vino</div>

          <div class="wineHubTitleRow">
            <h1 class="h1">{esc(wine_name)}</h1>
            {status_badge}
          </div>

          <div class="p">
            {esc(winery_name)} · aggiornato il {esc(updated_at)}
          </div>

          <div class="wineHubMeta">
            {vintage_html}
            {lot_html}
            {slug_html}
          </div>
        </div>

        <div class="wineHubStats">
          <div class="wineHubStat">
            <span>Etichette</span>
            <b>{labels_count}</b>
          </div>

          <div class="wineHubStat">
            <span>Pubbliche</span>
            <b>{pub_count}</b>
          </div>
        </div>
      </div>

      {render_guided_stepper(int(wine_id), "wine", workflow["completed"])}

      <div class="card" style="margin-top:18px;padding:22px" id="stato-etichetta">
        <div class="wineHubCardHead"><div><div class="wineHubSmallLabel">Stato etichetta</div><div class="h2">{esc(workflow['state'])}</div></div><span class="pill {'pill-green' if workflow['publishable'] else 'pill-muted'}">{workflow['percent']}% completo</span></div>
        <div style="height:10px;border-radius:999px;background:#e2e8f0;overflow:hidden;margin:14px 0"><div style="height:100%;width:{workflow['percent']}%;background:#14b8a6"></div></div>
        <p class="p">Conta i passi del percorso: {len(workflow['completed'])} di {len(STEPS)} fatti. La «Completezza» su 100 è un’altra misura: riguarda i controlli sui dati obbligatori.</p>
        {('<div class="note note-ok"><b>Etichetta pronta per la pubblicazione</b></div>' if workflow['publishable'] and not is_published else '')}
        {('<div class="note"><b>Dati mancanti:</b> ' + esc(', '.join(workflow['missing'])) + ('' if can_edit or workflow['missing'] == [NAME_LABEL] else '. Li completa chi ha il permesso di modifica.') + '</div>' if workflow['missing'] else '')}
        <div style="display:flex;gap:10px;flex-wrap:wrap;margin-top:14px">
          {main_action}
          {('<a class="btn" target="_blank" rel="noopener" href="/preview/' + esc(slug) + '">Apri anteprima</a>' if slug else '')}
        </div>
      </div>

      <div class="card wineHubActionBar">
        <details class="wineHubMore" id="altre-opzioni">
          <summary>Altre opzioni</summary>
          <div class="wineHubActionButtons">
            {public_action}
            {'' if is_published or not can_export else f'<a class="btn" href="/app/wine/{int(wine_id)}/export">Scarica QR</a>'}
            {f'<a class="btn" href="/app/wine/{int(wine_id)}/stampa">Stampa GS1</a>' if can_export and getattr(getattr(request.scope.get("app"), "state", None), "gs1_print", False) else ""}
            {new_label_action}
            {unpublish_action}
          </div>
          {management_section}
        </details>
      </div>
      <script>
        // I collegamenti a #gestione-grafica devono aprire anche il riquadro.
        if (location.hash === '#gestione-grafica') {{
          document.getElementById('altre-opzioni').open = true;
          document.getElementById('gestione-grafica').scrollIntoView();
        }}
      </script>

      <div class="wineHubAssetGrid">
        {front_card}
        {back_card}
      </div>

      {studio_note}

      <div class="card wineHubLabelsCard">
        <div class="wineHubCardHead">
          <div>
            <div class="wineHubSmallLabel">Etichette collegate</div>
            <div class="h2">Etichette del vino</div>
            {'' if role == 'studio' else '<div class="p" style="margin-top:4px">Premi «Apri» su un’etichetta per scegliere lo studio o il collaboratore che ci lavora.</div>'}
          </div>
        </div>

        <div class="wineHubLabelsList">
          {labels_html}
        </div>
      </div>

      <div class="note" style="margin-top:18px">
        La pubblicazione la fa sempre la cantina o l’amministratore.
      </div>

      <style>
        .wineHubWrap {{
          max-width:1180px;
          margin:0 auto;
        }}

        .wineHubHero {{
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
          grid-template-columns:minmax(0,1.35fr) 260px;
          gap:24px;
          align-items:end;
        }}

        .wineHubEyebrow {{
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

        .wineHubTitleRow {{
          display:flex;
          gap:12px;
          align-items:center;
          flex-wrap:wrap;
        }}

        .wineHubMeta {{
          display:flex;
          gap:10px;
          flex-wrap:wrap;
          margin-top:16px;
        }}

        .wineHubMeta span {{
          display:inline-flex;
          padding:8px 11px;
          border-radius:999px;
          background:rgba(255,255,255,.72);
          border:1px solid rgba(2,8,23,.07);
          color:#475569;
          font-size:12px;
          font-weight:850;
        }}

        .wineHubMeta b {{
          color:#0f172a;
          margin-left:4px;
        }}

        .wineHubStats {{
          display:grid;
          grid-template-columns:1fr 1fr;
          gap:12px;
        }}

        .wineHubStat {{
          border:1px solid rgba(2,8,23,.07);
          background:rgba(255,255,255,.72);
          border-radius:22px;
          padding:16px;
        }}

        .wineHubStat span {{
          display:block;
          font-size:12px;
          color:#64748b;
          font-weight:950;
          text-transform:uppercase;
          letter-spacing:.07em;
        }}

        .wineHubStat b {{
          display:block;
          margin-top:8px;
          font-size:34px;
          line-height:1;
          font-weight:950;
        }}

        .wineHubActionBar {{
          margin-top:18px;
        }}

        .wineHubMore summary {{
          cursor:pointer;
          font-weight:900;
        }}

        .wineHubActionButtons {{
          display:flex;
          gap:10px;
          flex-wrap:wrap;
          align-items:center;
          margin-top:14px;
        }}

        .wineHubAssetGrid {{
          display:grid;
          grid-template-columns:1fr 1fr;
          gap:18px;
          margin-top:18px;
        }}

        .wineHubAssetCard {{
          padding:22px;
        }}

        .wineHubManagementCard {{
          margin-top:18px;
          padding:22px;
        }}

        .wineHubManagementList {{
          display:grid;
          gap:10px;
        }}

        .wineHubManagementRow {{
          display:grid;
          grid-template-columns:minmax(0,1fr) minmax(180px,.8fr) auto;
          gap:12px;
          align-items:center;
          padding:12px 13px;
          border-radius:16px;
          background:rgba(248,250,252,.78);
        }}

        .wineHubManagementRow b,
        .wineHubManagementRow span {{
          display:block;
        }}

        .wineHubManagementRow b {{
          font-weight:950;
        }}

        .wineHubManagementRow span {{
          margin-top:3px;
          color:#64748b;
          font-weight:750;
        }}

        .wineHubManagementRow em {{
          display:inline-flex;
          padding:5px 9px;
          border-radius:999px;
          background:white;
          color:#475569;
          font-style:normal;
          font-weight:950;
        }}

        .wineHubManagementRow-assigned em {{
          background:rgba(236,253,245,.88);
          color:#0f766e;
        }}

        .wineHubManagementRow-pending em {{
          background:rgba(255,251,235,.92);
          color:#92400e;
        }}

        .wineHubManagementPicker {{
          display:grid;
          grid-template-columns:auto minmax(160px, 1fr) auto;
          gap:8px;
          align-items:center;
        }}

        .wineHubManagementPicker label {{
          margin:0;
          font-size:12px;
          font-weight:900;
          color:#475569;
        }}

        .wineHubManagementPicker select {{
          min-width:0;
        }}

        .wineHubManagementEmpty {{
          padding:14px;
          border-radius:16px;
          background:rgba(248,250,252,.78);
          color:#64748b;
          font-weight:800;
        }}

        .wineHubCardHead {{
          display:flex;
          justify-content:space-between;
          gap:14px;
          align-items:flex-start;
          margin-bottom:16px;
        }}

        .wineHubSmallLabel {{
          color:#64748b;
          font-size:12px;
          font-weight:950;
          text-transform:uppercase;
          letter-spacing:.08em;
        }}

        .wineHubImageBox {{
          border:1px solid rgba(2,8,23,.08);
          border-radius:22px;
          overflow:hidden;
          background:#fff;
        }}

        .wineHubImageBox img {{
          width:100%;
          height:320px;
          object-fit:cover;
          display:block;
        }}

        .wineHubImagePlaceholder {{
          min-height:260px;
          border:1px dashed rgba(2,8,23,.16);
          border-radius:22px;
          background:
            radial-gradient(circle at 20% 10%, rgba(191,245,230,.45), transparent 50%),
            rgba(255,255,255,.70);
          display:flex;
          align-items:center;
          justify-content:center;
          flex-direction:column;
          text-align:center;
          padding:24px;
        }}

        .wineHubImageIcon {{
          width:58px;
          height:58px;
          border-radius:20px;
          display:flex;
          align-items:center;
          justify-content:center;
          background:linear-gradient(135deg,rgba(191,245,230,.85),rgba(207,232,255,.85));
          font-size:26px;
          margin-bottom:12px;
        }}

        .wineHubImagePlaceholder b {{
          font-size:17px;
          font-weight:950;
        }}

        .wineHubImagePlaceholder span {{
          color:#64748b;
          font-size:13px;
          font-weight:750;
          margin-top:4px;
        }}

        .wineHubLabelsCard {{
          margin-top:18px;
          padding:22px;
        }}

        .wineHubLabelsList {{
          display:grid;
          gap:12px;
        }}

        .wineHubLabelRow {{
          display:flex;
          justify-content:space-between;
          gap:14px;
          align-items:center;
          padding:15px;
          border-radius:20px;
          border:1px solid rgba(2,8,23,.08);
          background:rgba(255,255,255,.76);
        }}

        .wineHubLabelRow:hover {{
          box-shadow:0 18px 45px rgba(2,8,23,.07);
          border-color:rgba(20,184,166,.18);
        }}

        .wineHubLabelTitle {{
          display:flex;
          gap:10px;
          align-items:center;
          flex-wrap:wrap;
          font-weight:950;
          letter-spacing:-.2px;
        }}

        .wineHubLabelMeta {{
          margin-top:6px;
          color:#64748b;
          font-size:13px;
          font-weight:750;
          line-height:1.4;
        }}

        .wineHubLabelActions {{
          display:flex;
          gap:10px;
          flex-wrap:wrap;
          align-items:center;
          justify-content:flex-end;
        }}

        .wineHubEmptyLabels {{
          display:flex;
          gap:16px;
          align-items:flex-start;
          box-shadow:none;
          background:rgba(255,255,255,.72);
        }}

        .wineHubEmptyIcon {{
          width:58px;
          height:58px;
          border-radius:20px;
          display:flex;
          align-items:center;
          justify-content:center;
          background:linear-gradient(135deg,rgba(191,245,230,.85),rgba(207,232,255,.85));
          font-size:26px;
          flex:0 0 auto;
        }}

        @media(max-width:980px) {{
          .wineHubHero,
          .wineHubAssetGrid {{
            grid-template-columns:1fr;
          }}

          .wineHubManagementRow {{
            grid-template-columns:1fr;
            align-items:flex-start;
          }}

          .wineHubManagementPicker {{
            grid-template-columns:1fr;
          }}

          .wineHubStats {{
            max-width:360px;
          }}
        }}

        @media(max-width:640px) {{
          .wineHubHero {{
            padding:22px;
          }}

          .wineHubStats {{
            grid-template-columns:1fr;
          }}

          .wineHubActionButtons .btn,
          .wineHubActionButtons form,
          .wineHubActionButtons button,
          .wineHubCardHead .btn,
          .wineHubLabelActions .btn {{
            width:100%;
          }}

          .wineHubCardHead,
          .wineHubLabelRow {{
            flex-direction:column;
            align-items:flex-start;
          }}

          .wineHubLabelActions {{
            width:100%;
            justify-content:flex-start;
          }}
        }}
      </style>
    </section>
    """

    msg = _known_text(_NOTICES, request.query_params.get("msg", ""))
    err = _known_text(_ERRORS, request.query_params.get("err", ""), "Operazione non riuscita. Riprova.")
    if role not in ("winery", "admin"):
        # Chi lavora sul lotto lo decide la cantina: le frasi su quella scelta sono solo per lei e per l'amministratore.
        msg, err = "" if msg in MANAGEMENT_NOTICES else msg, "" if err in MANAGEMENT_ERRORS else err

    return HTMLResponse(page(
        title="QRFACILE · Lotto vino",
        subtitle="Riepilogo del lotto",
        body_html=body,
        msg=msg,
        err=err,
        actions_html=actions,
        user_email=user.get("email", ""),
        role=role,
        credits=balances,
    ))
