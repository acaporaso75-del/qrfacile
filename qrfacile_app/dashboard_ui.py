# /opt/qrfacile/qrfacile_app/dashboard_ui.py

import html

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse
from psycopg.rows import dict_row

from qrfacile_app.ai_design import design_link
from qrfacile_app.auth_core import require_any_role
from qrfacile_app.db import pg
from qrfacile_app.g5_persona import is_collaborator
from qrfacile_app.guided_flow import mandatory_missing, row_problems
from qrfacile_app.ui_shell import banner, page, top_actions, esc
from qrfacile_app.ui_layout import pill
from qrfacile_app.services.collaboration_access import EXPORT_NOTE, studio_exportable_wines
from qrfacile_app.services.storage import versioned_upload_url
from qrfacile_app.wine_hub_ui import MANAGEMENT_ERRORS, MANAGEMENT_NOTICES
from qrfacile_app.wine_master_ui import CONNECT_A_WINERY

router = APIRouter()

# The list stops here: when there are more lots the page says so and points to the search.
_MAX_LOTS = 200
_NOTHING_SHARED = "La cantina deve ancora condividere un vino con te. Quando lo fa, lo trovi in questa pagina."


def _h(s: str) -> str:
    return html.escape(s or "")


def _thumb(asset_path: str | None, updated_at: object = "") -> str:
    if asset_path:
        return versioned_upload_url(asset_path, updated_at)
    return "/static/img/placeholder_label.svg"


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


def _admin_active_winery_id(cur, user_id: int) -> int | None:
    cur.execute(
        "SELECT admin_active_winery_id FROM users WHERE id=%s LIMIT 1",
        (int(user_id),),
    )
    r = cur.fetchone() or {}
    return int(r["admin_active_winery_id"]) if r.get("admin_active_winery_id") else None


def _admin_active_winery_name(cur, winery_id: int) -> str:
    cur.execute(
        "SELECT name FROM wineries WHERE id=%s LIMIT 1",
        (int(winery_id),),
    )
    r = cur.fetchone() or {}
    return (r.get("name") or "").strip()


# A new wine has no labels, so nobody is assigned to it: it is listed to the
# studios that may create wines for its winery, the same that may open it.
_NEW_WINE_FOR_STUDIO = """
  NOT EXISTS (SELECT 1 FROM wine_labels wl_new WHERE wl_new.wine_id=qw.id)
  AND EXISTS (
    SELECT 1 FROM studio_clients sc_new /* security-review: selection-only */
    WHERE sc_new.winery_id=qw.winery_id AND sc_new.studio_user_id=%s
      AND sc_new.can_view=TRUE AND sc_new.can_create=TRUE
  )
"""


def _studio_editable_wines(cur, studio_user_id: int) -> set[int]:
    """Wines whose data this studio may change: the same rule enforced when they are saved."""
    cur.execute(
        """
        SELECT qw.id
        FROM qr_wines qw
        JOIN studio_clients sc ON sc.winery_id=qw.winery_id
        WHERE sc.studio_user_id=%s AND sc.can_view=TRUE AND sc.can_edit=TRUE
          AND (
            EXISTS (
              SELECT 1 FROM wine_labels wl
              JOIN label_collaborators lc ON lc.wine_label_id=wl.id
              WHERE wl.wine_id=qw.id AND wl.winery_id=qw.winery_id AND lc.collaborator_user_id=sc.studio_user_id
                AND lc.active=TRUE AND lc.can_view=TRUE AND lc.can_edit=TRUE
            )
            OR (sc.can_create=TRUE AND NOT EXISTS (SELECT 1 FROM wine_labels wl WHERE wl.wine_id=qw.id))
          )
        """,
        (int(studio_user_id),),
    )
    return {int(row["id"]) for row in (cur.fetchall() or [])}


def _load_inline_management(cur, wine_ids: list[int], winery_ids: list[int]) -> tuple[dict[int, list[dict]], dict[int, list[dict]]]:
    labels_by_wine = {int(wine_id): [] for wine_id in wine_ids}
    studios_by_winery = {int(winery_id): [] for winery_id in winery_ids}

    if wine_ids:
        cur.execute(
            """
            SELECT
              wl.id AS label_id,
              wl.wine_id,
              wl.winery_id,
              active_lc.collaborator_user_id AS active_studio_user_id
            FROM wine_labels wl
            LEFT JOIN LATERAL (
              SELECT collaborator_user_id
              FROM label_collaborators
              WHERE wine_label_id=wl.id
                AND active=TRUE
                AND can_view=TRUE
              ORDER BY updated_at DESC NULLS LAST, id DESC
              LIMIT 1
            ) active_lc ON TRUE
            WHERE wl.wine_id = ANY(%s)
            ORDER BY wl.wine_id, wl.id
            """,
            (wine_ids,),
        )
        for row in cur.fetchall() or []:
            labels_by_wine.setdefault(int(row["wine_id"]), []).append(row)

    if winery_ids:
        cur.execute(
            """
            SELECT
              sc.winery_id,
              u.id AS studio_user_id,
              u.email,
              COALESCE(s.company_name, '') AS company_name
            FROM studio_clients sc /* security-review: selection-only */
            JOIN users u ON u.id = sc.studio_user_id
            LEFT JOIN studios s ON s.user_id = u.id
            WHERE sc.winery_id = ANY(%s)
              AND sc.can_view=TRUE
              AND lower(u.role) IN ('studio', 'collaborator')
            ORDER BY sc.winery_id, lower(COALESCE(NULLIF(s.company_name, ''), u.email))
            """,
            (winery_ids,),
        )
        for row in cur.fetchall() or []:
            studios_by_winery.setdefault(int(row["winery_id"]), []).append(row)

    return labels_by_wine, studios_by_winery


def _wine_management_active_id(labels: list[dict]) -> int:
    active_ids = {int(label.get("active_studio_user_id") or 0) for label in labels if int(label.get("active_studio_user_id") or 0) > 0}
    if labels and len(active_ids) == 1 and all(int(label.get("active_studio_user_id") or 0) in active_ids for label in labels):
        return active_ids.pop()
    return 0


def _management_picker(wine_id: int, labels: list[dict], studios: list[dict], return_to: str, can_invite: bool) -> str:
    active_id = _wine_management_active_id(labels)
    options = [f"<option value='self' {'selected' if active_id <= 0 else ''}>Gestisco io</option>"]
    for studio in studios:
        sid = int(studio["studio_user_id"])
        studio_name = (studio.get("company_name") or studio.get("email") or f"Studio {sid}").strip()
        selected = "selected" if sid == active_id else ""
        options.append(f"<option value='studio:{sid}' {selected}>{_h(studio_name)}</option>")
    if can_invite:
        options.append("<option value='invite'>+ Invita nuovo Studio</option>")

    return f"""
    <form method="post" action="/app/wine/{int(wine_id)}/management/set" class="dashboardManagementPicker">
      <input type="hidden" name="return_to" value="{_h(return_to)}">
      <span id="mgmt-label-{int(wine_id)}">Gestione grafica</span>
      <select aria-labelledby="mgmt-label-{int(wine_id)}" name="management_value">
        {''.join(options)}
      </select>
      <button class="btn" type="submit">Salva</button>
    </form>
    """


def _inline_management_controls(r: dict, role: str, labels_by_wine: dict[int, list[dict]], studios_by_winery: dict[int, list[dict]]) -> str:
    if role not in ("winery", "admin"):
        return ""

    wine_id = int(r["wine_id"])
    labels = labels_by_wine.get(wine_id, [])
    if not labels:
        return ""

    winery_id = int(r.get("winery_id") or 0)
    studios = studios_by_winery.get(winery_id, [])
    return_to = f"/app/dashboard?wine={wine_id}#wine-{wine_id}"
    return f"""
    <div class="dashboardManagementPickers" onclick="event.stopPropagation()">
      {_management_picker(wine_id, labels, studios, return_to, role == "winery")}
    </div>
    """


def _status_badge(status: str) -> str:
    status = (status or "").strip().lower()

    if status == "attiva":
        return pill("Attivo", "green")

    if status in ("bozza", "draft"):
        return pill("Bozza", "warn")

    if status:
        return pill(status.capitalize(), "muted")

    return pill("Bozza", "warn")


def _with_server_check(r: dict) -> dict:
    """The row as the publish route judges it: data that the server would refuse is not there."""
    problems = row_problems(r)
    if problems is None:
        return {**r, "check_failed": True}
    missing = mandatory_missing(problems)
    checked = {**r, "nutrition_ok": "Valori nutrizionali" not in missing}
    if "Riciclabilità" in missing:
        checked["recycle_count"] = 0
    if "Ingredienti" in missing:
        checked["ingredient_count"] = 0
    return checked


def _compliance_state(r: dict) -> tuple[str, list[str], list[str]]:
    """
    Semaforo leggero da dashboard.
    Non modifica nulla, non scrive su DB.
    Usa solo i dati già presenti nelle tabelle operative.
    """
    missing = []
    warnings = []

    wine_name = (r.get("wine_name") or "").strip()
    winery_name = (r.get("winery_name") or "").strip()
    slug = (r.get("slug") or "").strip()

    ingredient_count = int(r.get("ingredient_count") or 0)
    extra_ingredients = (r.get("extra_ingredients") or "").strip()

    allergen_count = int(r.get("allergen_count") or 0)
    has_allergen_flags = bool(r.get("contains_sulfites")) or bool(r.get("contains_egg")) or bool(r.get("contains_milk"))

    nutrition_ok = bool(r.get("nutrition_ok"))
    recycle_count = int(r.get("recycle_count") or 0)

    front_thumb = (r.get("front_thumb") or "").strip()
    back_thumb = (r.get("back_thumb") or "").strip()

    if not wine_name:
        missing.append("nome vino")

    if not winery_name:
        missing.append("cantina")

    if not slug:
        missing.append("codice pagina")

    if ingredient_count <= 0 and not extra_ingredients:
        missing.append("ingredienti")

    if allergen_count <= 0 and not has_allergen_flags:
        missing.append("allergeni")

    if not nutrition_ok:
        missing.append("valori nutrizionali")

    if recycle_count <= 0:
        missing.append("riciclabilità")

    if r.get("check_failed"):
        missing.append("controllo dei dati non riuscito, riprova tra poco")

    if not front_thumb:
        warnings.append("fronte etichetta")

    if not back_thumb:
        warnings.append("retro etichetta")

    if missing:
        return "red", missing, warnings

    if warnings:
        return "yellow", missing, warnings

    return "green", missing, warnings


def _compliance_badge_html(r: dict, can_edit: bool = True) -> str:
    state, missing, warnings = _compliance_state(r)

    if state == "green":
        return """
        <div class="dashboardCompliance dashboardComplianceGreen">
          <span class="dashboardComplianceDot"></span>
          <div>
            <b>Dati obbligatori completi</b>
            <small>Pronto per la pubblicazione</small>
          </div>
        </div>
        """

    if state == "yellow":
        if warnings == ["retro etichetta"]:
            # Only the optional back image is missing: the lot is complete.
            return f"""
            <div class="dashboardCompliance dashboardComplianceGreen">
              <span class="dashboardComplianceDot"></span>
              <div>
                <b>Dati obbligatori completi</b>
                <small>Facoltativo: {"aggiungi" if can_edit else "manca"} la foto del retro</small>
              </div>
            </div>
            """
        return """
        <div class="dashboardCompliance dashboardComplianceYellow">
          <span class="dashboardComplianceDot"></span>
          <div>
            <b>Quasi completo</b>
            <small>Manca: foto del fronte</small>
          </div>
        </div>
        """

    detail = ", ".join(missing)
    return f"""
    <div class="dashboardCompliance dashboardComplianceRed">
      <span class="dashboardComplianceDot"></span>
      <div>
        <b>Da completare</b>
        <small>Manca: {_h(detail)}</small>
      </div>
    </div>
    """


def _mini_check(label: str, ok: bool) -> str:
    cls = "ok" if ok else "ko"
    mark = "✓" if ok else "!"
    return f"""
    <span class="dashboardMiniCheck {cls}">
      <b>{mark}</b>{_h(label)}
    </span>
    """


def _lot_flags(r: dict) -> dict:
    ingredient_ok = int(r.get("ingredient_count") or 0) > 0 or bool((r.get("extra_ingredients") or "").strip())
    allergen_ok = (
        int(r.get("allergen_count") or 0) > 0
        or bool(r.get("contains_sulfites"))
        or bool(r.get("contains_egg"))
        or bool(r.get("contains_milk"))
    )
    nutrition_ok = bool(r.get("nutrition_ok"))
    recycle_ok = int(r.get("recycle_count") or 0) > 0
    # The back photo is optional: the front one is enough, as in the final check.
    images_ok = bool((r.get("front_thumb") or "").strip())
    preview_ok = bool((r.get("slug") or "").strip())
    published_ok = (r.get("status") or "").strip().lower() == "attiva"

    return {
        "ingredients": ingredient_ok,
        "allergens": allergen_ok,
        "nutrition": nutrition_ok,
        "recycle": recycle_ok,
        "images": images_ok,
        "preview": preview_ok,
        "published": published_ok,
    }


def _checks_html(r: dict) -> str:
    flags = _lot_flags(r)

    return f"""
    <div class="dashboardChecks" onclick="event.stopPropagation()">
      {_mini_check("Ingredienti", flags["ingredients"])}
      {_mini_check("Allergeni", flags["allergens"])}
      {_mini_check("Nutrizione", flags["nutrition"])}
      {_mini_check("Riciclabilità", flags["recycle"])}
      {_mini_check("Immagini", flags["images"])}
      {_mini_check("Anteprima", flags["preview"])}
      {_mini_check("Pubblicazione", flags["published"])}
    </div>
    """


def _dashboard_counts(rows: list[dict]) -> dict:
    complete = 0
    incomplete = 0
    published = 0

    for r in rows:
        state, missing, warnings = _compliance_state(r)

        if (r.get("status") or "").strip().lower() == "attiva":
            published += 1

        # A lot is complete when no mandatory data is missing and it is
        # published or has the front image. The back image is optional and never
        # makes a lot "incomplete" (it showed "0 complete / 0%" for a published wine).
        is_published = (r.get("status") or "").strip().lower() == "attiva"
        front_ok = bool((r.get("front_thumb") or "").strip())
        if not missing and (is_published or front_ok):
            complete += 1
        else:
            incomplete += 1

    return {
        "total": len(rows),
        "complete": complete,
        "incomplete": incomplete,
        "published": published,
    }


def _onboarding_check(label: str, done: int, total: int) -> str:
    ok = total > 0 and done == total
    cls = "ok" if ok else "todo"
    mark = "✓" if ok else str(done)
    detail = "completo" if ok else f"{done}/{total} lotti"

    if total == 0:
        mark = "0"
        detail = "nessun lotto"

    return f"""
    <div class="dashboardOnboardingCheck {cls}">
      <span>{_h(mark)}</span>
      <div>
        <b>{_h(label)}</b>
        <small>{_h(detail)}</small>
      </div>
    </div>
    """


def _can_export(r: dict, role: str) -> bool:
    return role != "studio" or bool(r.get("can_export"))


def _can_edit(r: dict, role: str) -> bool:
    return role != "studio" or bool(r.get("can_edit"))


def _primary_lot_cta(r: dict, role: str) -> str:
    wine_id = int(r["wine_id"])
    slug = _h(r.get("slug") or "")
    state, missing, warnings = _compliance_state(r)
    is_published = (r.get("status") or "").strip().lower() == "attiva"

    if missing and not _can_edit(r, role):
        return f'<a class="btn" href="/app/wine/{wine_id}/compliance">Guarda i dati</a>'

    if missing:
        return f'<a class="btn btn-primary" href="/app/wine/{wine_id}/compliance">Completa i dati obbligatori</a>'

    if "fronte etichetta" in warnings and not is_published and not _can_edit(r, role):
        return f'<a class="btn" href="/app/wine/{wine_id}/images">Guarda le foto</a>'

    if "fronte etichetta" in warnings and not is_published:
        return f'<a class="btn btn-primary" href="/app/wine/{wine_id}/images">Carica la foto dell’etichetta</a>'

    if is_published and slug:
        return f'<a class="btn btn-primary" href="/e/{slug}" target="_blank">Apri pagina pubblica</a>'

    if role in ("winery", "admin"):
        return f"""
        <form method="post" action="/app/wine/{wine_id}/publish" class="dashboardInlineForm">
          <button class="btn btn-primary" type="submit">Pubblica pagina ufficiale</button>
        </form>
        """

    # A studio never publishes: it checks the page and the winery does the rest.
    return f'<a class="btn btn-primary" href="/app/wine/{wine_id}/review">Controllo finale</a>'


def _next_step(rows: list[dict], role: str, can_create: bool = True, filtered: str = "", more: bool = False) -> tuple[str, str, str]:
    """The next useful thing this person may really do: who can only view is never told to change a wine.

    ``filtered`` says in words what narrows the list ("questa ricerca"), empty when every wine is listed.
    """
    if not rows and filtered:
        return ("Vedi tutti i vini", f"Nessun vino trovato con {filtered}.", "/app/dashboard")

    if not rows and not can_create:
        return ("Vai ad Area Studio", _NOTHING_SHARED, "/studio")

    if not rows:
        return ("Nuovo vino", "Aggiungi il primo vino; poi potrai creare i suoi lotti.", "/app/new-wine-master")

    ready, to_look_at = [], None
    for r in rows:
        state, missing, warnings = _compliance_state(r)
        wine_id = int(r["wine_id"])
        name = (r.get("wine_name") or "lotto").strip()
        published_row = (r.get("status") or "").strip().lower() == "attiva"
        no_photo = "fronte etichetta" in warnings and not published_row

        if not missing and not no_photo:
            ready.append(r)
            continue

        if not _can_edit(r, role):
            to_look_at = to_look_at or (
                ("Guarda i dati", f"In {name} mancano: {', '.join(missing)}. Li completa chi ha il permesso di modifica.", f"/app/wine/{wine_id}/compliance")
                if missing else
                ("Guarda le foto", f"Per {name} manca la foto del fronte. La carica chi ha il permesso di modifica.", f"/app/wine/{wine_id}/images")
            )
            continue

        if missing:
            return ("Completa i dati obbligatori", f"Riparti da {name}: mancano {', '.join(missing)}.", f"/app/wine/{wine_id}/compliance")

        return ("Carica la foto dell’etichetta", f"Per {name} manca la foto del fronte.", f"/app/wine/{wine_id}/images")

    for r in ready:
        if (r.get("status") or "").strip().lower() != "attiva":
            wine_id = int(r["wine_id"])
            name = (r.get("wine_name") or "lotto").strip()
            if role in ("winery", "admin"):
                return ("Pubblica pagina ufficiale", f"{name} è completo: puoi procedere alla pubblicazione.", f"/app/wine/{wine_id}/review")
            return ("Anteprima", f"{name} è completo: controlla l’anteprima prima della consegna.", f"/app/wine/{wine_id}/review")

    if to_look_at:
        return to_look_at

    first = rows[0]
    slug = (first.get("slug") or "").strip()
    shown = f"I {_MAX_LOTS} lotti mostrati sono online." if more else ("I vini mostrati sono online." if filtered else "")
    if slug and not can_create:
        return ("Apri pagina pubblica", shown or "I vini che segui sono online.", f"/e/{slug}")

    if slug:
        return ("Crea un nuovo lotto", f"{shown or 'I tuoi vini sono online.'} Quando hai un nuovo lotto, crealo da qui.", "/app/new-wine")

    return ("Nuovo lotto", "Aggiungi un nuovo lotto quando hai una nuova etichetta da preparare.", "/app/new-wine")


def _first_wine_checklist(rows: list[dict], master_count: int, role: str, *, full: bool = False) -> str:
    """Step-by-step guide shown until the first wine page is published."""
    if role not in ("winery", "admin") or any(_lot_flags(r)["published"] for r in rows):
        return ""
    first = rows[0] if rows else None
    flags = _lot_flags(first) if first else {}
    wine_id = int(first["wine_id"]) if first else 0
    base = f"/app/wine/{wine_id}" if wine_id else ""
    # The QR exists, and never changes, from the moment the lot is created.
    qr_ready = bool(first and flags["preview"] and _can_export(first, role))
    steps = [
        ("Dai un nome al tuo vino", master_count > 0 or bool(rows), "/app/new-wine-master"),
        ("Crea il lotto: ottieni il QR", bool(rows), "/app/new-wine"),
        ("Ingredienti e allergeni", bool(flags.get("ingredients") and flags.get("allergens")), f"{base}/compliance#ingredienti"),
        ("Valori nutrizionali", bool(flags.get("nutrition")), f"{base}/compliance#nutrizione"),
        ("Riciclabilità", bool(flags.get("recycle")), f"{base}/compliance#riciclabilita"),
        # The back photo is optional: only the front one keeps this step open.
        ("Foto dell’etichetta", bool(first and (first.get("front_thumb") or "").strip()), f"{base}/images"),
        ("Controlla e pubblica", False, f"{base}/review"),
        ("Scarica il QR per la tipografia", False, f"{base}/export"),
    ]
    current = next((i for i, (_label, done, _href) in enumerate(steps) if not done), len(steps) - 1)
    items = []
    for i, (label, done, href) in enumerate(steps):
        early_qr = qr_ready and i == len(steps) - 1
        reachable = early_qr or (i <= current and (i < 2 or wine_id))
        state = "Fatto" if done else ("Da fare adesso" if i == current else ("Puoi farlo già ora" if early_qr else "Dopo"))
        cls = "firstWineStep" + (" done" if done else "") + (" current" if i == current else "")
        title = f'<a href="{_h(href)}">{_h(label)}</a>' if reachable and not done else _h(label)
        items.append(f'<li class="{cls}"><span>{"✓" if done else i + 1}</span><div><b>{title}</b><small>{state}</small></div></li>')
    heading = "h2" if full else "h1"
    cta_label, _cta_done, cta_href = steps[current]
    return f"""
    <section class="card firstWine" aria-labelledby="first-wine-title">
      <div class="dashboardSectionKicker">Il tuo primo vino</div>
      <{heading} class="h2" style="margin:0" id="first-wine-title">Segui questi passi, uno alla volta</{heading}>
      <div class="p">Premi Salva a ogni passo: puoi interrompere e riprendere quando vuoi.</div>
      <ol class="firstWineSteps">{''.join(items)}</ol>
      <a class="btn btn-primary firstWineCta" href="{_h(cta_href)}">Continua: {_h(cta_label)}</a>
      <style>
        .firstWine{{margin-bottom:18px;border:2px solid #14b8a6}}
        .firstWineSteps{{list-style:none;margin:14px 0;padding:0;display:grid;grid-template-columns:repeat(auto-fit,minmax(210px,1fr));gap:10px}}
        .firstWineStep{{display:flex;gap:10px;align-items:center;padding:10px 12px;border:1px solid rgba(2,8,23,.09);border-radius:14px;background:#fff}}
        .firstWineStep span{{display:grid;place-items:center;flex:0 0 30px;height:30px;border-radius:10px;background:#e2e8f0;font-weight:900}}
        .firstWineStep b{{display:block;font-size:14px}}.firstWineStep small{{color:#556377}}
        .firstWineStep.done span{{background:#dcfce7;color:#166534}}
        .firstWineStep.current{{border-color:#14b8a6;background:#f0fdfa}}.firstWineStep.current span{{background:#0f766e;color:#fff}}
        .firstWineCta{{font-size:16px;padding:14px 18px}}
      </style>
    </section>
    """


def _onboarding_html(rows: list[dict], role: str, can_create: bool = True, filtered: str = "", more: bool = False) -> str:
    counts = _dashboard_counts(rows)
    total = counts["total"]
    progress = int(round((counts["complete"] / total) * 100)) if total else 0

    checklist = {
        "Ingredienti": 0,
        "Allergeni": 0,
        "Nutrizione": 0,
        "Riciclabilità": 0,
        "Immagini": 0,
        "Anteprima": 0,
        "Pubblicazione": 0,
    }

    for r in rows:
        flags = _lot_flags(r)
        checklist["Ingredienti"] += 1 if flags["ingredients"] else 0
        checklist["Allergeni"] += 1 if flags["allergens"] else 0
        checklist["Nutrizione"] += 1 if flags["nutrition"] else 0
        checklist["Riciclabilità"] += 1 if flags["recycle"] else 0
        checklist["Immagini"] += 1 if flags["images"] else 0
        checklist["Anteprima"] += 1 if flags["preview"] else 0
        checklist["Pubblicazione"] += 1 if flags["published"] else 0

    checks_html = "".join([_onboarding_check(label, done, total) for label, done in checklist.items()])
    next_label, next_text, next_href = _next_step(rows, role, can_create, filtered, more)
    only_shown = ""
    if more:
        among = f" tra quelli trovati con {filtered}" if filtered else ""
        only_shown = f"I numeri contano solo i {_MAX_LOTS} lotti mostrati{among}."
    elif filtered:
        only_shown = f"I numeri contano solo i lotti trovati con {filtered}."

    return f"""
    <section class="dashboardOnboarding card">
      <div class="dashboardOnboardingHead">
        <div>
          <div class="dashboardSectionKicker">I tuoi vini</div>
          <div class="h2">Cosa è pronto e cosa manca</div>
          <div class="p">
            Per ogni dato obbligatorio vedi quanti lotti sono a posto, e qual è la prossima cosa utile da fare.
            {only_shown}
          </div>
        </div>

        <div class="dashboardProgressBox">
          <div class="dashboardProgressLabel">
            <span>Avanzamento</span>
            <b>{progress}%</b>
          </div>
          <div class="dashboardProgressTrack">
            <span style="width:{progress}%"></span>
          </div>
        </div>
      </div>


      <div class="dashboardOnboardingGrid">
        <div class="dashboardChecklist">
          {checks_html}
        </div>

        <div class="dashboardNextStep">
          <span>Passo consigliato</span>
          <b>{_h(next_label)}</b>
          <small>{_h(next_text)}</small>
          <div class="dashboardNextActions">
            <a class="btn btn-primary" href="{_h(next_href)}">{_h(next_label)}</a>
          </div>
        </div>
      </div>
    </section>
    """


def _wine_card(r: dict, role: str = "", labels_by_wine: dict[int, list[dict]] | None = None, studios_by_winery: dict[int, list[dict]] | None = None, notice: str = "") -> str:
    slug = r.get("slug") or ""
    wine_id = int(r["wine_id"])

    front = _thumb(r.get("front_thumb"), r.get("front_updated_at"))
    back = _thumb(r.get("back_thumb"), r.get("back_updated_at"))

    wine_name = _h(r.get("wine_name") or "Senza nome")
    winery_name = _h(r.get("winery_name") or "")
    vintage = _h(str(r.get("vintage") or "").strip())
    lot = _h(r.get("lot") or "-")
    slug_safe = _h(slug)

    badge = _status_badge(r.get("status") or "")
    compliance = _compliance_badge_html(r, _can_edit(r, role))
    checks = _checks_html(r)

    vintage_html = ""
    if vintage:
        vintage_html = f"<span class='dashboardMetaPill'>Annata {vintage}</span>"

    preview_link = f'<a class="btn" href="/preview/{slug_safe}" target="_blank">Anteprima della pagina</a>' if slug_safe else ""
    primary_cta = _primary_lot_cta(r, role)
    worker_html = _worker_summary_html(r, role)
    export_links = f"<span>{EXPORT_NOTE}</span>"
    if _can_export(r, role):
        export_links = f"""
            <a class="dashboardInlineLink" href="/app/wine/{wine_id}?tab=export">
              Esportazione QR
            </a>
            <a class="dashboardInlineLink" href="/app/wine/{wine_id}">
              Pubblicazione e QR
            </a>"""
    management_controls = _inline_management_controls(r, role, labels_by_wine or {}, studios_by_winery or {})
    # In cima alla scheda: dopo «Salva» il browser arriva qui, non all'inizio della pagina.
    notice_html = f'<div style="padding:18px 18px 0" onclick="event.stopPropagation()">{notice}</div>' if notice else ""

    return f"""
    <article id="wine-{wine_id}" class="card dashboardWineCard" onclick="window.location='/app/wine/{wine_id}'">
      {notice_html}
      <div class="dashboardWineMain">
        <div class="dashboardThumbs">
          <div class="dashboardThumbBox">
            <img src="{front}" alt="Etichetta fronte">
            <span>Fronte</span>
          </div>

          <div class="dashboardThumbBox">
            <img src="{back}" alt="Etichetta retro">
            <span>Retro</span>
          </div>
        </div>

        <div class="dashboardWineContent">
          <div class="dashboardWineTop">
            <div class="dashboardWineInfo">
              <div class="dashboardWineTitleRow">
                <h2>{wine_name}</h2>
                {badge}
              </div>

              <div class="dashboardWineryName">{winery_name}</div>

              <div class="dashboardMeta">
                {vintage_html}
                <span class="dashboardMetaPill">Lotto {lot}</span>
                <span class="dashboardMetaPill">Codice pagina {slug_safe or "-"}</span>
              </div>

              {checks}
              {worker_html}
              {management_controls}
            </div>

            <div class="dashboardWineRight" onclick="event.stopPropagation()">
              {compliance}

              <div class="dashboardWineActions">
                <a class="btn" href="/app/wine/{wine_id}?tab=images">Immagini</a>
                {preview_link}
                {primary_cta}
              </div>
            </div>
          </div>

          <div class="dashboardWineFooter" onclick="event.stopPropagation()">
            <a class="dashboardInlineLink" href="/app/wine/{wine_id}/compliance">
              Dati obbligatori
            </a>
            {export_links}
          </div>
        </div>
      </div>
    </article>
    """


def _waiting_label_count(r: dict, labels: list[dict]) -> int:
    """Etichette ancora libere che un invito in attesa riguarda: si contano le etichette, non gli inviti."""
    invited = set(r.get("pending_label_ids") or [])
    return sum(
        1 for label in labels
        if not label.get("active_studio_user_id") and (r.get("pending_for_wine") or label["label_id"] in invited)
    )


def _worker_summary_html(r: dict, role: str = "") -> str:
    label_count = int(r.get("label_count") or 0)
    assigned_count = int(r.get("assigned_label_count") or 0)
    pending_count = int(r.get("pending_invite_count") or 0)
    names = (r.get("assigned_studio_names") or "").strip()
    waiting_count = int(r.get("waiting_label_count") or 0)
    self_count = max(label_count - assigned_count - waiting_count, 0)
    states = int(bool(self_count)) + int(bool(assigned_count)) + int(bool(waiting_count))
    note = "C’è un invito in attesa." if pending_count > 0 else ""

    if role == "studio":
        # Niente gestione mista o inviti: rivelerebbero il lavoro di altri studi.
        tone = "assigned"
        status = "Studio o collaboratore" if label_count else "Ancora senza etichette"
        detail = names
        note = ""
    elif label_count > 1 and states > 1:
        tone = "mixed"
        status = "Gestione mista"
        detail = names
    elif assigned_count > 0:
        tone = "assigned"
        status = "Studio o collaboratore"
        detail = names
    elif pending_count > 0:
        tone = "pending"
        status = "Invito in attesa"
        detail = note = ""
    else:
        tone = "self"
        status = "Gestisco io"
        detail = ""

    return f"""
    <div class="dashboardManagement dashboardManagement-{tone}" onclick="event.stopPropagation()">
      <div class="dashboardManagementText">
        <span>Gestione</span>
        <b>{_h(status)}</b>
        {f'<small>{_h(detail)}</small>' if detail else ''}
        {f'<small>{note}</small>' if note else ''}
      </div>
    </div>
    """


@router.get("/app/dashboard", response_class=HTMLResponse)
def dashboard(request: Request, q: str = "", work: str = "all", view: str = ""):
    user = require_any_role(request, ("winery", "studio", "admin"))

    role = (user.get("role") or "").lower().strip()
    uid = int(user["id"])
    q = (q or "").strip()

    active_context_name = ""
    balances = {"wine": 0, "generic": 0}
    rows = []
    allowed_winery_ids = []
    master_count = 0
    can_create = True
    linked_studio = False

    with pg() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            balances = _balances(cur, uid)

            if role == "admin":
                active = _admin_active_winery_id(cur, uid)

                if not active:
                    actions = (
                        pill(f"QR vino disponibili: {balances['wine']}", "green") + " " +
                        top_actions(
                            ("/admin", "Admin"),
                            ("/app/start", "Menu"),
                            ("/logout", "Esci"),
                        )
                    )

                    body_html = """
                    <section class="dashboardWrap">
                      <div class="dashboardHero">
                        <div>
                          <div class="dashboardEyebrow">Contesto richiesto</div>
                          <div class="h1">Seleziona una cantina</div>
                          <div class="p">
                            Come amministratore devi prima scegliere la cantina su cui lavorare.
                            Da lì potrai vedere lotti, QR code, immagini ed esportazioni.
                          </div>
                        </div>
                      </div>

                      <div class="card" style="margin-top:18px">
                        <div class="h2">Nessun contesto cantina attivo</div>
                        <div class="p">
                          Vai nella console admin e seleziona la cantina operativa.
                        </div>
                        <div style="margin-top:18px">
                          <a class="btn btn-primary" href="/admin">Vai su Admin</a>
                        </div>
                      </div>
                    </section>
                    """

                    return HTMLResponse(page(
                        title="QRFACILE · Dashboard",
                        subtitle="Dashboard",
                        body_html=design_link("wine") + body_html,
                        actions_html=actions,
                        role=role,
                        user_email=user.get("email", ""),
                        credits=balances,
                    ))

                allowed_winery_ids = [active]
                active_context_name = _admin_active_winery_name(cur, active)

            elif role == "studio":
                cur.execute(
                    f"""
                    SELECT wl.winery_id
                    FROM label_collaborators lc
                    JOIN wine_labels wl ON wl.id=lc.wine_label_id
                    JOIN studio_clients sc
                      ON sc.studio_user_id=lc.collaborator_user_id
                     AND sc.winery_id=wl.winery_id
                    WHERE lc.collaborator_user_id=%s
                      AND lc.active=TRUE AND lc.can_view=TRUE AND sc.can_view=TRUE
                    UNION
                    SELECT qw.winery_id FROM qr_wines qw WHERE {_NEW_WINE_FOR_STUDIO}
                    """,
                    (uid, uid),
                )
                allowed_winery_ids = [int(x["winery_id"]) for x in (cur.fetchall() or [])]
                if not allowed_winery_ids:
                    # Connected, but nothing shared yet: the normal page explains it.
                    cur.execute(
                        "SELECT 1 FROM studio_clients /* security-review: selection-only */ "
                        "WHERE studio_user_id=%s AND can_view=TRUE LIMIT 1",
                        (uid,),
                    )
                    linked_studio = bool(cur.fetchone())

            else:
                cur.execute(
                    "SELECT id FROM wineries WHERE owner_user_id=%s",
                    (uid,),
                )
                allowed_winery_ids = [int(x["id"]) for x in (cur.fetchall() or [])]

            if not allowed_winery_ids and not linked_studio:
                if role == "studio":
                    actions = (
                        pill(f"QR vino disponibili: {balances['wine']}", "green") + " " +
                        top_actions(
                            ("/app/start", "Menu"),
                            ("/studio", "Area Studio"),
                            ("/app/billing", "Crediti"),
                            ("/logout", "Esci"),
                        )
                    )

                    collaborator = is_collaborator(request)
                    body_html = f"""
                    <section class="dashboardWrap">
                      <div class="dashboardHero">
                        <div>
                          <div class="dashboardEyebrow">{"Collaboratore" if collaborator else "Studio grafico"}</div>
                          <div class="h1">Inizia collegando una cantina</div>
                          <div class="p">
                            Questo account{"" if collaborator else " Studio"} non ha ancora cantine collegate.
                            {CONNECT_A_WINERY}
                          </div>
                        </div>
                      </div>

                      <div class="card" style="margin-top:18px">
                        <div class="h2">Cosa puoi fare adesso</div>
                        <div class="p" style="margin-top:8px">
                          Da Area Studio puoi creare inviti, vedere le cantine collegate e accedere al lavoro operativo.
                        </div>

                        <div class="row" style="margin-top:18px;gap:10px;flex-wrap:wrap">
                          <a class="btn btn-primary" href="/studio">Vai ad Area Studio</a>
                          <a class="btn" href="/app/billing">Crediti e piani</a>
                          <a class="btn" href="/studio/settings">Impostazioni Studio</a>
                          <a class="btn" href="/app/start">Torna al menu</a>
                        </div>
                      </div>

                      <div class="card" style="margin-top:14px">
                        <div class="h2">Come funziona l’invito</div>
                        <div class="p" style="margin-top:8px;line-height:1.6">
                          1. In Area Studio crei un invito per la cantina.<br>
                          2. La cantina apre il link, accede o si registra, e accetta l’invito.<br>
                          3. QRFACILE crea automaticamente il collegamento tra {"te e la cantina" if collaborator else "Studio e Cantina"}.<br>
                          4. Da quel momento potrai lavorare sui QR e sulle etichette autorizzate.
                        </div>
                      </div>
                    </section>
                    """

                    return HTMLResponse(page(
                        title="QRFACILE · Dashboard Studio",
                        subtitle="Dashboard Studio",
                        body_html=design_link("wine") + body_html,
                        actions_html=actions,
                        role=role,
                        user_email=user.get("email", ""),
                        credits=balances,
                    ))

                actions = (
                    pill(f"QR vino disponibili: {balances['wine']}", "green") + " " +
                    top_actions(
                        ("/app/start", "Menu"),
                        ("/logout", "Esci"),
                    )
                )

                body_html = """
                <section class="dashboardWrap">
                  <div class="dashboardHero">
                    <div>
                      <div class="dashboardEyebrow">Dashboard</div>
                      <div class="h1">Nessuna cantina disponibile</div>
                      <div class="p">
                        Non risultano cantine collegate a questo account.
                      </div>
                    </div>
                  </div>
                </section>
                """

                return HTMLResponse(page(
                    title="QRFACILE · Dashboard",
                    subtitle="Dashboard",
                    body_html=design_link("wine") + body_html,
                    actions_html=actions,
                    role=role,
                    user_email=user.get("email", ""),
                    credits=balances,
                ))

            where = "qw.winery_id = ANY(%s)"
            params = [allowed_winery_ids]
            if role == "studio":
                where += f"""
                AND (EXISTS (
                  SELECT 1 FROM wine_labels wl_scope
                  JOIN label_collaborators lc_scope ON lc_scope.wine_label_id=wl_scope.id
                  JOIN studio_clients sc_scope
                    ON sc_scope.studio_user_id=lc_scope.collaborator_user_id
                   AND sc_scope.winery_id=wl_scope.winery_id
                  WHERE wl_scope.wine_id=qw.id
                    AND lc_scope.collaborator_user_id=%s
                    AND lc_scope.active=TRUE AND lc_scope.can_view=TRUE
                    AND sc_scope.can_view=TRUE
                ) OR ({_NEW_WINE_FOR_STUDIO}))
                """
                params.extend([uid, uid])
            work = (work or "all").strip().lower()
            # Per uno studio il filtro direbbe se sul vino lavorano o sono invitati altri.
            if role == "studio" or work not in ("all", "self", "assigned", "pending"):
                work = "all"

            if role == "studio":
                # A studio starts lots only for the wineries that let it create.
                cur.execute(
                    """
                    SELECT COUNT(DISTINCT sc.winery_id)::int AS wineries, COUNT(wm.id)::int AS n
                    FROM studio_clients sc /* security-review: selection-only */
                    LEFT JOIN wines_master wm ON wm.winery_id=sc.winery_id
                    WHERE sc.studio_user_id=%s AND sc.can_view=TRUE AND sc.can_create=TRUE
                    """,
                    (uid,),
                )
                found = cur.fetchone() or {}
                can_create = int(found.get("wineries") or 0) > 0
                master_count = int(found.get("n") or 0)
            else:
                cur.execute(
                    """
                    SELECT COUNT(*)::int AS n
                    FROM wines_master
                    WHERE winery_id = ANY(%s)
                    """,
                    (allowed_winery_ids,),
                )
                master_count = int((cur.fetchone() or {}).get("n") or 0)

            if q:
                where += """
                AND (
                  lower(qw.wine_name) LIKE %s
                  OR lower(COALESCE(qw.lot,'')) LIKE %s
                  OR lower(COALESCE(qi.slug,'')) LIKE %s
                )
                """
                like = f"%{q.lower()}%"
                params.extend([like, like, like])

            invite_cols = set() if role == "studio" else _columns(cur, "invites")
            only_studio_id = uid if role == "studio" else None

            pending_select = "0::int AS pending_invite_count"
            pending_join = ""
            pending_exists = "FALSE"
            if {"invite_type", "label_id", "wine_id", "status"} <= invite_cols:
                # Come il messaggio di «Gestisco io»: un invito alla cantina non affida questo vino, anche se ne porta il numero.
                pending = """
                  FROM invites i
                  WHERE i.winery_id = qw.winery_id
                    AND i.status = 'pending' AND i.expires_at > now()
                    AND ((i.invite_type = 'wine' AND i.wine_id = qw.id)
                         OR (i.invite_type = 'label' AND i.label_id IN (
                             SELECT wl_p.id FROM wine_labels wl_p WHERE wl_p.wine_id = qw.id)))
                """
                pending_select = "COALESCE(pinv.pending_invite_count, 0) AS pending_invite_count"
                pending_select += ", pinv.pending_for_wine, pinv.pending_label_ids"
                pending_join = (
                    "LEFT JOIN LATERAL (SELECT COUNT(*)::int AS pending_invite_count, BOOL_OR(i.invite_type = 'wine') AS pending_for_wine,"
                    " ARRAY_AGG(i.label_id) FILTER (WHERE i.invite_type = 'label') AS pending_label_ids" + pending + ") pinv ON TRUE"
                )
                pending_exists = "EXISTS (SELECT 1" + pending + ")"

            assigned_exists = """
            EXISTS (
              SELECT 1
              FROM wine_labels wl_a
              JOIN label_collaborators lc_a ON lc_a.wine_label_id = wl_a.id
              WHERE wl_a.wine_id = qw.id
                AND lc_a.active = TRUE
                AND lc_a.can_view = TRUE
            )
            """

            if work == "assigned":
                where += f" AND {assigned_exists}"
            elif work == "pending":
                where += f" AND {pending_exists}"
            elif work == "self":
                where += f" AND NOT {assigned_exists} AND NOT {pending_exists}"

            cur.execute(
                f"""
                SELECT
                  qw.id AS wine_id,
                  qw.winery_id,
                  qw.wine_name,
                  qw.vintage,
                  qw.lot,
                  qw.contains_sulfites,
                  qw.contains_egg,
                  qw.contains_milk,
                  qi.slug,
                  qi.status,
                  w.name AS winery_name,
                  wa_front.img_thumb AS front_thumb,
                  wa_back.img_thumb AS back_thumb,
                  wa_front.updated_at AS front_updated_at,
                  wa_back.updated_at AS back_updated_at,
                  COALESCE(ing.ingredient_count, 0) AS ingredient_count,
                  ing.ingredient_names,
                  COALESCE(allg.allergen_count, 0) AS allergen_count,
                  COALESCE(rec.recycle_count, 0) AS recycle_count,
                  COALESCE(lbl.label_count, 0) AS label_count,
                  lbl.first_label_id,
                  COALESCE(lca.assigned_label_count, 0) AS assigned_label_count,
                  COALESCE(lca.assigned_studio_names, '') AS assigned_studio_names,
                  {pending_select},
                  COALESCE(wm.extra_ingredients, '') AS extra_ingredients,
                  to_jsonb(wn) AS nutrition,
                  rec.recycle_items
                FROM qr_wines qw
                JOIN qr_items qi ON qi.id = qw.qr_item_id
                JOIN wineries w ON w.id = qw.winery_id

                LEFT JOIN wine_assets wa_front
                  ON wa_front.wine_id = qw.id
                 AND wa_front.kind='front'

                LEFT JOIN wine_assets wa_back
                  ON wa_back.wine_id = qw.id
                 AND wa_back.kind='back'

                LEFT JOIN (
                  SELECT wi.wine_id, COUNT(*)::int AS ingredient_count, jsonb_agg(im.name) AS ingredient_names
                  FROM wine_ingredients wi
                  LEFT JOIN ingredients_master im ON im.id = wi.ingredient_id
                  GROUP BY wi.wine_id
                ) ing ON ing.wine_id = qw.id

                LEFT JOIN (
                  SELECT wine_id, COUNT(*)::int AS allergen_count
                  FROM wine_allergens
                  GROUP BY wine_id
                ) allg ON allg.wine_id = qw.id

                LEFT JOIN (
                  SELECT wine_id, COUNT(*)::int AS recycle_count,
                    jsonb_agg(jsonb_build_object('component', component, 'product', product, 'code', code,
                                                 'extra_code', extra_code, 'note', note)) AS recycle_items
                  FROM wine_recycle_items
                  GROUP BY wine_id
                ) rec ON rec.wine_id = qw.id

                LEFT JOIN (
                  SELECT wine_id, COUNT(*)::int AS label_count, MIN(id)::int AS first_label_id
                  FROM wine_labels
                  GROUP BY wine_id
                ) lbl ON lbl.wine_id = qw.id

                LEFT JOIN (
                  SELECT
                    wl.wine_id,
                    COUNT(DISTINCT wl.id)::int AS assigned_label_count,
                    STRING_AGG(DISTINCT COALESCE(NULLIF(s.company_name, ''), u.email), ', ') AS assigned_studio_names
                  FROM wine_labels wl
                  JOIN label_collaborators lc ON lc.wine_label_id = wl.id
                  JOIN users u ON u.id = lc.collaborator_user_id
                  LEFT JOIN studios s ON s.user_id = u.id
                  WHERE lc.active=TRUE AND lc.can_view=TRUE
                    AND (%s::bigint IS NULL OR lc.collaborator_user_id=%s::bigint)
                  GROUP BY wl.wine_id
                ) lca ON lca.wine_id = qw.id

                {pending_join}

                LEFT JOIN wine_nutrition wn
                  ON wn.wine_id = qw.id

                LEFT JOIN wine_meta wm
                  ON wm.wine_id = qw.id

                WHERE {where}
                ORDER BY qw.id DESC
                LIMIT {_MAX_LOTS + 1}
                """,
                (only_studio_id, only_studio_id, *params),
            )

            rows = cur.fetchall() or []
            more = len(rows) > _MAX_LOTS
            rows = [_with_server_check(r) for r in rows[:_MAX_LOTS]]

            if role in ("winery", "admin"):
                wine_ids = [int(r["wine_id"]) for r in rows]
                winery_ids = sorted({int(r["winery_id"]) for r in rows if r.get("winery_id")})
                labels_by_wine, studios_by_winery = _load_inline_management(cur, wine_ids, winery_ids)
                rows = [{**r, "waiting_label_count": _waiting_label_count(r, labels_by_wine.get(int(r["wine_id"]), []))} for r in rows]
            else:
                labels_by_wine, studios_by_winery = {}, {}
                exportable = studio_exportable_wines(cur, uid)
                editable = _studio_editable_wines(cur, uid)
                rows = [{**r, "can_export": int(r["wine_id"]) in exportable, "can_edit": int(r["wine_id"]) in editable} for r in rows]

    create_actions = (("/app/new-wine-master", "Nuovo vino"), ("/app/new-wine", "Nuovo lotto")) if can_create else ()
    actions = (
        pill(f"QR vino disponibili: {balances['wine']}", "green") + " " +
        top_actions(
            ("/app/start", "Menu"),
            *create_actions,
            ("/app/new-external", "QR Link"),
            ("/app/billing", "Crediti"),
            ("/logout", "Esci"),
        )
    )

    new_lot_btn = '<a class="btn" href="/app/new-wine">Nuovo lotto</a>'
    toolbar_new_lot_btn = '<a class="btn btn-primary" href="/app/new-wine">Nuovo lotto</a>'
    no_master_notice = ""
    if master_count <= 0:
        new_lot_btn = '<span class="btn" aria-disabled="true" style="opacity:.58;cursor:not-allowed">Nuovo lotto</span>'
        toolbar_new_lot_btn = '<span class="btn btn-primary" aria-disabled="true" style="opacity:.58;cursor:not-allowed">Nuovo lotto</span>'
        no_master_notice = """
        <div class="note" style="margin-top:12px">
          Aggiungi prima un <b>vino</b>: ogni lotto si collega a un vino già presente.
        </div>
        """
        if not can_create:
            no_master_notice = """
            <div class="note" style="margin-top:12px">Per creare un lotto chiedi alla cantina il permesso di creare.</div>
            """

    qr_definitive_notice = """
    <div class="note" style="margin-top:14px">
      Il QR generato è già quello definitivo e può essere inviato immediatamente al tipografo.
      La pagina pubblica non sarà visibile finché non saranno completati tutti i dati obbligatori
      e la pubblicazione non sarà confermata.
    </div>
    """

    filtered = "questa ricerca" if q else ("questo filtro" if work != "all" else "")
    # Dall'indirizzo si accettano solo le frasi note, e solo per chi può scegliere chi lavora sul lotto.
    msg, err = request.query_params.get("msg", ""), request.query_params.get("err", "")
    msg = msg if role != "studio" and msg in MANAGEMENT_NOTICES else ""
    err = err if role != "studio" and err in MANAGEMENT_ERRORS else ""
    notice, notice_wine = banner(msg, err), request.query_params.get("wine", "")
    beside_wine = bool(notice) and notice_wine in {str(r["wine_id"]) for r in rows}
    cards_html = "\n".join([
        _wine_card(r, role, labels_by_wine, studios_by_winery, notice if beside_wine and str(r["wine_id"]) == notice_wine else "")
        for r in rows])

    if not cards_html:
        empty_message = "Nessun lotto trovato"
        empty_detail = "Crea il primo lotto vino."
        empty_reset = ""
        if filtered:
            empty_detail = "Nessun lotto corrisponde al filtro scelto."
            empty_reset = f'<a class="btn" href="/app/dashboard">{"Azzera ricerca" if q else "Togli il filtro"}</a>'
        empty_actions = f"""
              <a class="btn btn-primary" href="/app/new-wine-master">Crea nuovo vino</a>
              {toolbar_new_lot_btn}
              {empty_reset}"""

        if not can_create:
            empty_message = "Nessun vino condiviso"
            empty_detail = _NOTHING_SHARED
            empty_actions = empty_reset or '<a class="btn" href="/studio">Vai ad Area Studio</a>'

        if q:
            empty_message = "Nessun risultato per la ricerca"
            empty_detail = "Prova con nome vino, lotto o codice pagina diverso."

        cards_html = f"""
        <div class="dashboardEmpty card">
          <div class="dashboardEmptyIcon">🍷</div>
          <div>
            <div class="h2">{empty_message}</div>
            <div class="p">{empty_detail}</div>
            <div style="margin-top:18px;display:flex;gap:12px;flex-wrap:wrap">
              {empty_actions}
            </div>
          </div>
        </div>
        """

    context_html = ""
    if active_context_name:
        context_html = f"""
        <div class="dashboardContextBox">
          <div>Contesto admin</div>
          <b>{esc(active_context_name)}</b>
        </div>
        """

    counts = _dashboard_counts(rows)
    onboarding_html = _onboarding_html(rows, role, can_create, filtered, more)
    counted = f" (sui {_MAX_LOTS} mostrati)" if more else (" (solo lotti trovati)" if filtered else "")
    more_notice = ""
    if more:
        others = (
            "La ricerca ne ha trovati altri più vecchi. Scrivi un testo più preciso per trovarli."
            if q else
            "Ce ne sono altri più vecchi. Per trovarli scrivi il nome del vino, il lotto o il codice pagina nella ricerca qui sopra."
        )
        more_notice = f"""
        <div class="note" role="status" style="margin-top:14px"><b>Qui vedi i {_MAX_LOTS} lotti più recenti.</b> {others}</div>
        """
    # When some lots are not listed, "no published wine" cannot be told from these rows.
    first_wine_html = "" if filtered or more else _first_wine_checklist(rows, master_count, role, full=view == "full")

    work_filter_html = "" if role == "studio" else f"""
          <div>
            <label for="dash-work" style="margin-top:0">Chi lavora</label>
            <select id="dash-work" name="work">
              <option value="all" {'selected' if work == 'all' else ''}>Tutte</option>
              <option value="self" {'selected' if work == 'self' else ''}>Gestisco io</option>
              <option value="assigned" {'selected' if work == 'assigned' else ''}>Studio o collaboratore</option>
              <option value="pending" {'selected' if work == 'pending' else ''}>Invito in attesa</option>
            </select>
          </div>
    """

    # First-wine mode: until the first page is published a winery sees only
    # the step-by-step checklist (and its draft), not three overlapping
    # panels with the same buttons. ?view=full shows everything.
    opening = (
        "Aggiungi prima il vino, poi crea i suoi lotti, verifica i dati obbligatori e pubblica solo quando tutto è pronto."
        if can_create else
        "Qui trovi i vini che le cantine hanno condiviso con te, con i dati già presenti e quelli che mancano."
    )
    first_wine_mode = bool(first_wine_html) and role == "winery" and view != "full"
    full_dashboard_html = "" if first_wine_mode else f"""
      <div class="dashboardHero">
        <div>
          <div class="dashboardEyebrow">Elenco dei vini</div>

          <div class="dashboardHeroTop">
            <div>
              <h1 class="h1" style="margin:0">Etichette e lotti</h1>
              <div class="p">
                {opening}
              </div>
              <div class="dashboardHeroActions">
                {'<a class="btn btn-primary" href="/app/new-wine-master">Nuovo vino</a>' if can_create else ''}
                {new_lot_btn}
                <a class="btn" href="/app/labels/search">Ricerca avanzata</a>
              </div>
              {no_master_notice}
              {qr_definitive_notice}
            </div>

            {context_html}
          </div>
        </div>

        <div class="dashboardHeroStats">
          <div class="dashboardStat">
            <span>Lotti completi{counted}</span>
            <b>{counts['complete']}</b>
          </div>

          <div class="dashboardStat">
            <span>Incompleti{counted}</span>
            <b>{counts['incomplete']}</b>
          </div>

          <div class="dashboardStat">
            <span>Pubblicati{counted}</span>
            <b>{counts['published']}</b>
          </div>
        </div>
      </div>

      {onboarding_html}

      <div class="dashboardToolbar card">
        <form method="get" class="dashboardSearchForm">
          <div>
            <label for="dash-q" style="margin-top:0">Cerca per nome del vino, lotto o codice pagina</label>
            <input id="dash-q" class="input" name="q" value="{_h(q)}" placeholder="Es. Falanghina, lotto L25">
          </div>

          {work_filter_html}

          <div class="dashboardToolbarActions">
            <button class="btn btn-primary" type="submit">Cerca</button>
            <a class="btn" href="/app/dashboard">Azzera</a>
            {toolbar_new_lot_btn}
          </div>
        </form>
        {more_notice}
      </div>

    """
    if first_wine_mode:
        cards_html = (
            '<div class="h2" style="margin:8px 0 12px">Il tuo vino in preparazione</div>' + cards_html
            if rows else ""
        )
        cards_html += '<p class="p" style="margin-top:14px"><a href="/app/dashboard?view=full">Vedi la pagina completa</a></p>'
        actions = pill(f"QR vino disponibili: {balances['wine']}", "green") + " " + top_actions(("/logout", "Esci"))

    body = f"""
    <section class="dashboardWrap">
      {first_wine_html}
      {full_dashboard_html}
      <div class="dashboardList">
        {cards_html}
      </div>

      <style>
        .dashboardWrap {{
          max-width:1180px;
          margin:0 auto;
        }}

        .dashboardHero {{
          border:1px solid rgba(2,8,23,.08);
          border-radius:28px;
          overflow:hidden;
          box-shadow:0 24px 80px rgba(2,8,23,.08);
          background:linear-gradient(135deg,rgba(255,255,255,.98),rgba(248,252,250,.94));
          padding:30px;
          display:grid;
          grid-template-columns:1.4fr .8fr;
          gap:24px;
          align-items:end;
        }}

        .dashboardEyebrow {{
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

        .dashboardHeroTop {{
          display:flex;
          justify-content:space-between;
          gap:18px;
          align-items:flex-start;
          flex-wrap:wrap;
        }}

        .dashboardHeroActions {{
          display:flex;
          gap:10px;
          flex-wrap:wrap;
          margin-top:18px;
        }}

        .dashboardContextBox {{
          border:1px solid rgba(2,8,23,.08);
          background:rgba(255,255,255,.72);
          border-radius:20px;
          padding:14px 16px;
          min-width:190px;
        }}

        .dashboardContextBox div {{
          color:#64748b;
          font-size:12px;
          font-weight:900;
          text-transform:uppercase;
          letter-spacing:.07em;
        }}

        .dashboardContextBox b {{
          display:block;
          margin-top:5px;
          font-size:15px;
        }}

        .dashboardHeroStats {{
          display:grid;
          grid-template-columns:repeat(3,minmax(0,1fr));
          gap:12px;
        }}

        .dashboardStat {{
          border:1px solid rgba(2,8,23,.07);
          background:rgba(255,255,255,.72);
          border-radius:22px;
          padding:16px;
        }}

        .dashboardStat span {{
          display:block;
          font-size:12px;
          color:#64748b;
          font-weight:900;
        }}

        .dashboardStat b {{
          display:block;
          margin-top:6px;
          font-size:30px;
          line-height:1;
          font-weight:950;
        }}

        .dashboardOnboarding {{
          margin-top:18px;
          padding:20px;
        }}

        .dashboardOnboardingHead {{
          display:flex;
          justify-content:space-between;
          gap:20px;
          align-items:flex-start;
        }}

        .dashboardSectionKicker {{
          color:#0f766e;
          font-size:12px;
          font-weight:950;
          letter-spacing:.08em;
          text-transform:uppercase;
          margin-bottom:6px;
        }}

        .dashboardProgressBox {{
          min-width:230px;
          border:1px solid rgba(2,8,23,.08);
          background:rgba(248,250,252,.78);
          border-radius:18px;
          padding:14px;
        }}

        .dashboardProgressLabel {{
          display:flex;
          justify-content:space-between;
          gap:12px;
          align-items:center;
        }}

        .dashboardProgressLabel span {{
          color:#64748b;
          font-size:12px;
          font-weight:900;
        }}

        .dashboardProgressLabel b {{
          font-size:20px;
          font-weight:950;
        }}

        .dashboardProgressTrack {{
          height:9px;
          margin-top:10px;
          border-radius:999px;
          overflow:hidden;
          background:#e2e8f0;
        }}

        .dashboardProgressTrack span {{
          display:block;
          height:100%;
          border-radius:999px;
          background:#0f766e;
        }}

        .dashboardGlobalState {{
          display:grid;
          grid-template-columns:repeat(3,minmax(0,1fr));
          gap:10px;
          margin-top:18px;
        }}

        .dashboardGlobalState div {{
          border:1px solid rgba(2,8,23,.07);
          border-radius:18px;
          background:rgba(255,255,255,.72);
          padding:13px;
        }}

        .dashboardGlobalState span {{
          display:block;
          color:#64748b;
          font-size:12px;
          font-weight:900;
        }}

        .dashboardGlobalState b {{
          display:block;
          margin-top:4px;
          font-size:24px;
          font-weight:950;
        }}

        .dashboardOnboardingGrid {{
          display:grid;
          grid-template-columns:minmax(0,1fr) 300px;
          gap:16px;
          margin-top:18px;
        }}

        .dashboardChecklist {{
          display:grid;
          grid-template-columns:repeat(3,minmax(0,1fr));
          align-content:start;
          gap:10px;
        }}

        .dashboardOnboardingCheck {{
          display:flex;
          gap:10px;
          align-items:flex-start;
          border:1px solid rgba(2,8,23,.07);
          border-radius:18px;
          background:rgba(255,255,255,.72);
          padding:12px;
        }}

        .dashboardOnboardingCheck span {{
          width:28px;
          height:28px;
          border-radius:999px;
          display:inline-flex;
          align-items:center;
          justify-content:center;
          flex:0 0 auto;
          font-size:12px;
          font-weight:950;
          background:#b45309;
          color:#fff;
        }}

        .dashboardOnboardingCheck.ok span {{
          background:#0f766e;
        }}

        .dashboardOnboardingCheck b {{
          display:block;
          font-size:13px;
          font-weight:950;
        }}

        .dashboardOnboardingCheck small {{
          display:block;
          margin-top:3px;
          color:#64748b;
          font-size:11px;
          font-weight:800;
        }}

        .dashboardNextStep {{
          border:1px solid rgba(15,118,110,.16);
          background:rgba(236,253,245,.62);
          border-radius:20px;
          padding:16px;
        }}

        .dashboardNextStep span {{
          color:#0f766e;
          font-size:12px;
          font-weight:950;
          text-transform:uppercase;
          letter-spacing:.07em;
        }}

        .dashboardNextStep b {{
          display:block;
          margin-top:7px;
          font-size:22px;
          font-weight:950;
          letter-spacing:-.25px;
        }}

        .dashboardNextStep small {{
          display:block;
          margin-top:7px;
          color:#475569;
          font-size:13px;
          font-weight:750;
          line-height:1.45;
        }}

        .dashboardNextActions {{
          display:flex;
          gap:10px;
          flex-wrap:wrap;
          margin-top:16px;
        }}

        .dashboardInlineForm {{
          display:inline;
          margin:0;
        }}

        .dashboardToolbar {{
          margin-top:18px;
        }}

        .dashboardSearchForm {{
          display:grid;
          grid-template-columns:minmax(0,1fr) 220px auto;
          gap:16px;
          align-items:end;
        }}

        .dashboardToolbarActions {{
          display:flex;
          gap:10px;
          flex-wrap:wrap;
          justify-content:flex-end;
        }}

        .dashboardList {{
          display:grid;
          gap:16px;
          margin-top:18px;
        }}

        .dashboardWineCard {{
          cursor:pointer;
          padding:0;
          overflow:hidden;
        }}

        .dashboardWineCard:hover {{
          transform:translateY(-2px);
          border-color:rgba(20,184,166,.22);
        }}

        .dashboardWineMain {{
          display:grid;
          grid-template-columns:170px minmax(0,1fr);
          gap:18px;
          padding:18px;
        }}

        .dashboardThumbs {{
          display:grid;
          grid-template-columns:1fr 1fr;
          align-items:start;
          gap:10px;
        }}

        .dashboardThumbBox {{
          position:relative;
          border:1px solid rgba(2,8,23,.08);
          border-radius:18px;
          overflow:hidden;
          min-height:128px;
          background:
            radial-gradient(circle at 20% 10%, rgba(191,245,230,.45), transparent 50%),
            rgba(255,255,255,.78);
        }}

        .dashboardThumbBox img {{
          width:100%;
          height:128px;
          object-fit:cover;
          display:block;
        }}

        .dashboardThumbBox span {{
          position:absolute;
          left:8px;
          bottom:8px;
          padding:4px 8px;
          border-radius:999px;
          background:rgba(255,255,255,.84);
          font-size:11px;
          font-weight:900;
          color:#334155;
          border:1px solid rgba(2,8,23,.06);
        }}

        .dashboardWineContent {{
          min-width:0;
          display:flex;
          flex-direction:column;
          justify-content:space-between;
          gap:18px;
        }}

        .dashboardWineTop {{
          display:flex;
          justify-content:space-between;
          gap:18px;
          align-items:flex-start;
        }}

        .dashboardWineInfo {{
          min-width:0;
          flex:1;
        }}

        .dashboardWineRight {{
          min-width:230px;
          max-width:310px;
          display:grid;
          gap:12px;
          justify-items:end;
        }}

        .dashboardWineTitleRow {{
          display:flex;
          gap:10px;
          align-items:center;
          flex-wrap:wrap;
        }}

        .dashboardWineTitleRow h2 {{
          margin:0;
          font-size:24px;
          line-height:1.12;
          letter-spacing:-.45px;
        }}

        .dashboardWineryName {{
          margin-top:8px;
          color:#64748b;
          font-weight:800;
        }}

        .dashboardMeta {{
          display:flex;
          gap:8px;
          flex-wrap:wrap;
          margin-top:12px;
        }}

        .dashboardMetaPill {{
          display:inline-flex;
          align-items:center;
          padding:7px 10px;
          border-radius:999px;
          background:rgba(255,255,255,.72);
          border:1px solid rgba(2,8,23,.07);
          color:#475569;
          font-size:12px;
          font-weight:900;
        }}

        .dashboardChecks {{
          display:flex;
          gap:8px;
          flex-wrap:wrap;
          margin-top:14px;
        }}

        .dashboardMiniCheck {{
          display:inline-flex;
          align-items:center;
          gap:6px;
          padding:7px 10px;
          border-radius:999px;
          border:1px solid rgba(2,8,23,.07);
          background:rgba(255,255,255,.70);
          font-size:11px;
          font-weight:950;
          color:#475569;
        }}

        .dashboardMiniCheck b {{
          width:17px;
          height:17px;
          border-radius:999px;
          display:inline-flex;
          align-items:center;
          justify-content:center;
          font-size:11px;
          line-height:1;
        }}

        .dashboardMiniCheck.ok {{
          color:#0f766e;
          background:rgba(236,253,245,.78);
          border-color:rgba(20,184,166,.15);
        }}

        .dashboardMiniCheck.ok b {{
          background:#0f766e;
          color:#fff;
        }}

        .dashboardMiniCheck.ko {{
          color:#92400e;
          background:rgba(255,251,235,.78);
          border-color:rgba(245,158,11,.18);
        }}

        .dashboardMiniCheck.ko b {{
          background:#b45309;
          color:#fff;
        }}

        .dashboardManagement {{
          margin-top:12px;
          display:flex;
          align-items:center;
          justify-content:space-between;
          gap:10px;
          max-width:520px;
          min-height:40px;
        }}

        .dashboardManagementText {{
          min-width:0;
          display:grid;
          gap:2px;
        }}

        .dashboardManagementText span {{
          color:#64748b;
          font-size:11px;
          font-weight:900;
          text-transform:uppercase;
          letter-spacing:.06em;
        }}

        .dashboardManagementText b {{
          display:inline-flex;
          align-items:center;
          width:max-content;
          max-width:220px;
          padding:5px 9px;
          border-radius:999px;
          background:rgba(248,250,252,.92);
          color:#0f172a;
          font-weight:950;
          white-space:nowrap;
          overflow:hidden;
          text-overflow:ellipsis;
        }}

        .dashboardManagementText small {{
          color:#334155;
          font-weight:850;
          line-height:1.25;
          display:-webkit-box;
          -webkit-line-clamp:2;
          -webkit-box-orient:vertical;
          overflow:hidden;
        }}

        .dashboardManagement-assigned b {{
          background:rgba(236,253,245,.88);
          color:#0f766e;
        }}

        .dashboardManagement-pending b {{
          background:rgba(255,251,235,.92);
          color:#92400e;
        }}

        .dashboardManagement-mixed b {{
          background:rgba(239,246,255,.92);
          color:#1d4ed8;
        }}

        .dashboardManagementAction {{
          display:inline-flex;
          align-items:center;
          flex:0 0 auto;
          padding:6px 10px;
          border-radius:999px;
          background:white;
          color:#0f172a;
          font-weight:900;
          white-space:nowrap;
          box-shadow:inset 0 0 0 1px rgba(2,8,23,.08);
        }}

        .dashboardManagementPickers {{
          margin-top:10px;
          display:grid;
          gap:8px;
        }}

        .dashboardManagementPicker {{
          display:grid;
          grid-template-columns:minmax(92px, 140px) minmax(160px, 1fr) auto;
          gap:8px;
          align-items:center;
          max-width:520px;
        }}

        .dashboardManagementPicker span {{
          font-size:12px;
          font-weight:900;
          color:#475569;
        }}

        .dashboardManagementPicker select {{
          min-width:0;
        }}

        .dashboardCompliance {{
          width:100%;
          display:flex;
          align-items:flex-start;
          gap:10px;
          padding:12px 13px;
          border-radius:18px;
          border:1px solid rgba(2,8,23,.08);
          background:rgba(255,255,255,.72);
          text-align:left;
        }}

        .dashboardComplianceDot {{
          width:12px;
          height:12px;
          border-radius:999px;
          margin-top:4px;
          flex:0 0 auto;
        }}

        .dashboardCompliance b {{
          display:block;
          font-size:13px;
          font-weight:950;
          line-height:1.2;
        }}

        .dashboardCompliance small {{
          display:block;
          margin-top:3px;
          color:#475569;
          font-size:11px;
          font-weight:800;
          line-height:1.35;
        }}

        .dashboardComplianceGreen {{
          background:rgba(236,253,245,.78);
          border-color:rgba(20,184,166,.17);
        }}

        .dashboardComplianceGreen .dashboardComplianceDot {{
          background:#10b981;
          box-shadow:0 0 0 4px rgba(16,185,129,.13);
        }}

        .dashboardComplianceYellow {{
          background:rgba(255,251,235,.84);
          border-color:rgba(245,158,11,.18);
        }}

        .dashboardComplianceYellow .dashboardComplianceDot {{
          background:#f59e0b;
          box-shadow:0 0 0 4px rgba(245,158,11,.13);
        }}

        .dashboardComplianceRed {{
          background:rgba(254,242,242,.84);
          border-color:rgba(239,68,68,.18);
        }}

        .dashboardComplianceRed .dashboardComplianceDot {{
          background:#ef4444;
          box-shadow:0 0 0 4px rgba(239,68,68,.12);
        }}

        .dashboardWineActions {{
          display:flex;
          gap:10px;
          flex-wrap:wrap;
          justify-content:flex-end;
        }}

        .dashboardWineFooter {{
          display:flex;
          gap:10px;
          flex-wrap:wrap;
          padding-top:14px;
          border-top:1px solid rgba(2,8,23,.07);
        }}

        .dashboardInlineLink {{
          display:inline-flex;
          padding:8px 11px;
          border-radius:999px;
          background:rgba(236,253,245,.70);
          border:1px solid rgba(20,184,166,.12);
          font-size:12px;
          font-weight:900;
          color:#0f766e;
        }}

        .dashboardEmpty {{
          display:flex;
          gap:16px;
          align-items:flex-start;
        }}

        .dashboardEmptyIcon {{
          width:58px;
          height:58px;
          border-radius:20px;
          display:flex;
          align-items:center;
          justify-content:center;
          background:linear-gradient(135deg,rgba(191,245,230,.85),rgba(207,232,255,.85));
          font-size:28px;
          flex:0 0 auto;
        }}

        @media(max-width:1050px) {{
          .dashboardHero {{
            grid-template-columns:1fr;
          }}

          .dashboardSearchForm,
          .dashboardOnboardingGrid {{
            grid-template-columns:1fr;
          }}

          .dashboardOnboardingHead {{
            flex-direction:column;
          }}

          .dashboardProgressBox {{
            width:100%;
          }}

          .dashboardChecklist {{
            grid-template-columns:repeat(2,minmax(0,1fr));
          }}

          .dashboardToolbarActions {{
            justify-content:flex-start;
          }}
        }}

        @media(max-width:920px) {{
          .dashboardWineTop {{
            flex-direction:column;
          }}

          .dashboardWineRight {{
            width:100%;
            max-width:none;
            justify-items:start;
          }}

          .dashboardWineActions {{
            justify-content:flex-start;
          }}

          .dashboardManagementPicker {{
            grid-template-columns:1fr;
          }}
        }}

        @media(max-width:820px) {{
          .dashboardHeroStats,
          .dashboardGlobalState {{
            grid-template-columns:1fr;
          }}

          .dashboardWineMain {{
            grid-template-columns:1fr;
          }}
        }}

        @media(max-width:560px) {{
          .dashboardHero {{
            padding:22px;
          }}

          .dashboardThumbs {{
            grid-template-columns:1fr 1fr;
          }}

          .dashboardChecklist {{
            grid-template-columns:1fr;
          }}

          .dashboardWineActions .btn,
          .dashboardToolbarActions .btn,
          .dashboardHeroActions .btn,
          .dashboardNextActions .btn {{
            width:100%;
          }}
        }}
      </style>
    </section>
    """

    return HTMLResponse(page(
        title="QRFACILE · Dashboard",
        subtitle="Dashboard",
        body_html=design_link("wine") + body,
        actions_html=actions,
        msg="" if beside_wine else msg,
        err="" if beside_wine else err,
        role=role,
        user_email=user.get("email", ""),
        credits=balances,
    ))
