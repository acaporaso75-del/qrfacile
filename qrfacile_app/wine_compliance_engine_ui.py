from __future__ import annotations

import logging
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse
from psycopg.rows import dict_row

from qrfacile_app.auth_core import require_any_role
from qrfacile_app.db import pg
from qrfacile_app.guided_flow import (
    mandatory_missing, publication_problems, publication_warnings, saved_missing_fields,
)
from qrfacile_app.publish_routes import _can_publish, _load_wine
from qrfacile_app.services import wine_ingredients
from qrfacile_app.services.collaboration_access import require_wine_access, require_studio_wine_assignment
from qrfacile_app.services.recycling_catalog import normalize_recycling_items
from qrfacile_app.services.wine_compliance_advisor import gate_rules
from qrfacile_app.services.wine_compliance_explainability import run_explainable_wine_compliance
from qrfacile_app.ui_shell import esc, page

router = APIRouter(tags=["wine-compliance-engine"])
logger = logging.getLogger("qrfacile.compliance_report")


def italian_datetime(value) -> str:
    """Date and time as read in Italy; «—» when it is not a date. Without a time zone it is UTC, as we save it."""
    try:
        moment = value if isinstance(value, datetime) else datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return "—"
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(ZoneInfo("Europe/Rome")).strftime("%d/%m/%Y alle %H:%M")


def _load_payload(wine_id: int, user: dict) -> dict:
    if str(user.get("role") or "").strip().lower() == "studio":
        # Same rule as the data and photo pages: it also covers a new wine without labels.
        require_studio_wine_assignment(user, wine_id, "view")
    else:
        # That rule does not check owners and admins: here nobody else has done it.
        require_wine_access(user, wine_id, "view")
    return _read_payload(wine_id)


def _read_payload(wine_id: int) -> dict:
    """Saved data of the wine: whoever calls it has already checked the access."""
    with pg() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                """
                SELECT qw.id AS wine_id, qw.winery_id, qw.wine_name, qw.vintage, qw.lot,
                       w.name AS winery_name, w.owner_user_id
                FROM qr_wines qw
                JOIN wineries w ON w.id = qw.winery_id
                WHERE qw.id=%s
                LIMIT 1
                """,
                (int(wine_id),),
            )
            wine = cur.fetchone()
            if not wine:
                raise HTTPException(404, "Vino non trovato")

            cur.execute(
                """SELECT energy_kj, energy_kcal, fat, saturates, carbs, sugars, protein, salt
                   FROM wine_nutrition WHERE wine_id=%s LIMIT 1""",
                (int(wine_id),),
            )
            nutrition = cur.fetchone() or {}

            ingredients = [row["name"] for row in wine_ingredients.load(cur, int(wine_id))]

            cur.execute(
                """SELECT COALESCE(am.name, wa.custom_text) AS name
                   FROM wine_allergens wa
                   LEFT JOIN allergens_master am ON am.id=wa.allergen_id
                   WHERE wa.wine_id=%s ORDER BY COALESCE(am.name, wa.custom_text)""",
                (int(wine_id),),
            )
            allergens = [row["name"] for row in cur.fetchall() if row.get("name")]

            cur.execute(
                """SELECT component, product, code, extra_code, note
                   FROM wine_recycle_items WHERE wine_id=%s ORDER BY component""",
                (int(wine_id),),
            )
            recycle = normalize_recycling_items(
                {row["component"]: dict(row) for row in cur.fetchall()}
            )

            cur.execute(
                """SELECT extra_ingredients, story_text, public_theme
                   FROM wine_meta WHERE wine_id=%s LIMIT 1""",
                (int(wine_id),),
            )
            meta = cur.fetchone() or {}

    return {
        "wine": dict(wine),
        "nutrition": dict(nutrition),
        "ingredients": ingredients,
        "allergens": allergens,
        "recycle": recycle,
        "meta": dict(meta),
    }


# What the engine measured, in words. A name that is not here is shown as it is.
_PROOF_NAMES = {
    "wine_name": "Nome del vino", "master_count": "Ingredienti dall’elenco", "extra_present": "Ingredienti a testo libero",
    "count": "Quanti", "energy_kj": "Energia (kJ)", "energy_kcal": "Energia (kcal)",
    "expected_kcal_technical": "Energia attesa (kcal)", "tolerance": "Tolleranza",
    "invalid_fields": "Valori negativi", "missing_fields": "Valori mancanti",
    "catalog_version": "Versione del catalogo", "source": "Fonte", "component_count": "Componenti",
    "known_codes": "Codici riconosciuti", "missing_codes": "Senza codice", "custom_codes": "Codici personalizzati",
    "mismatches": "Incongruenze", "all_known_and_consistent": "Tutti riconosciuti e coerenti",
    "component": "Componente", "code": "Codice", "material": "Materiale",
    "expected_code": "Codice atteso", "expected_components": "Componenti previsti",
}
_PROOF_WORDS = {
    "fat": "grassi", "saturates": "acidi grassi saturi", "carbs": "carboidrati", "sugars": "zuccheri", "protein": "proteine",
    "salt": "sale", "bottle": "bottiglia", "closure": "tappo", "capsule": "capsula", "label": "etichetta",
    "box": "scatola", "other": "altro",
}
# Only these hold the engine's own words: what the winery wrote is never translated.
_PROOF_LISTS = ("invalid_fields", "missing_fields", "missing_codes", "component", "expected_components")


def _proof_name(key) -> str:
    return _PROOF_NAMES.get(str(key)) or str(key).replace("_", " ").capitalize()


def _proof_text(key, value) -> str:
    if value is None or value == "":
        return "Manca"
    if value == [] or value == {}:
        return "Nessuno"
    if isinstance(value, bool):
        return "Sì" if value else "No"
    if isinstance(value, dict):
        return ", ".join(f"{_proof_name(name)}: {_proof_text(name, item)}" for name, item in value.items())
    if isinstance(value, (list, tuple)):
        return ("; " if any(isinstance(item, dict) for item in value) else ", ").join(_proof_text(key, item) for item in value)
    if key in _PROOF_LISTS:
        return ", ".join(_PROOF_WORDS.get(word, word) for word in str(value).split(", "))
    return str(value)


def _evidence_html(value) -> str:
    if not value:
        return "—"
    if isinstance(value, dict):
        return "<dl class='ceEvidence'>" + "".join(
            f"<dt>{esc(_proof_name(key))}</dt>"
            f"<dd>{esc(_proof_text(key, item))}</dd>"
            for key, item in value.items()
        ) + "</dl>"
    return esc(str(value))


# Engine rules whose error means that the data is not there.
_ABSENT_RULES = {"QRF-CORE-001", "QRF-ELABEL-ING-001", "QRF-ELABEL-NUT-001"}


def _outcome(item: dict, missing: list[str]) -> tuple[str, str]:
    """Words and colour of one check: what stops the publication is never shown as a simple advice."""
    status, rule = str(item.get("status") or ""), str(item.get("rule_id") or "")
    if status != "PASS" and rule in gate_rules(missing):
        return "Manca", "err"
    if status == "ERROR":
        return ("Manca" if rule in _ABSENT_RULES else "Da correggere"), "err"
    return ("A posto", "ok") if status == "PASS" else ("Da controllare", "warn")


ARCHIVE_NOTE = ("Qui non mostriamo il controllo fatto al momento di pubblicare: dove manca trovi «—». "
                "Per sapere se il vino si può pubblicare oggi apri il report di conformità.")


def _report_html(
    report: dict, *, verified_at: datetime | None = None, missing: list[str] | None = (), archived: bool = False
) -> str:
    """``missing`` comes from the publish gate; None means that it could not be read.

    An ``archived`` report has no gate of its own: it never says that the wine can be published nor how many data miss.
    """
    if archived:
        missing = None
    # An archived report without a readable date is never shown as made now.
    if verified_at is None and not archived:
        verified_at = datetime.now(timezone.utc)
    date_html = f"<div class='p'>Verifica del {esc(italian_datetime(verified_at))}.</div>" if verified_at else ""
    score = esc(str(report.get("score") if report.get("score") is not None else "—"))
    problems = publication_problems(report, list(missing or []))
    todo = mandatory_missing(problems)
    rows, proofs = [], []
    for item in report["results"]:
        outcome, badge_class = _outcome(item, list(missing or []))
        title = esc(str(item.get("title") or ""))
        sources = item.get("knowledge") or []
        source_html = "".join(
            f"<div class='ceSource'><b>{esc(source.get('reference') or source.get('title') or '')}</b>"
            f"<span>{esc(source.get('article') or source.get('summary') or '')}</span></div>"
            for source in sources
        ) or "—"
        rows.append(
            f"""
            <tr>
              <td data-title='Esito'><span class='ceBadge {badge_class}'>{outcome}</span></td>
              <td data-title='Controllo'><b>{title}</b></td>
              <td data-title='Motivo'>{esc(str(item.get('explanation') or ''))}</td>
              <td data-title='Cosa fare'>{esc(item.get('remediation') or '—')}</td>
              <td data-title='Fonte e contesto'><div>{source_html}</div></td>
            </tr>
            """
        )
        proofs.append(
            f"<div class='ceProof'><b>{title}</b>"
            f"<div class='ceRule'>{esc(str(item.get('rule_id') or ''))} · {esc(str(item.get('version') or ''))}</div>"
            f"{_evidence_html(item.get('evidence'))}</div>"
        )

    publishable = bool(report.get("publishable")) and not problems
    if missing is None and publishable:
        publish_text = "—"
        general_status = "Nessun errore bloccante nei controlli archiviati" if archived else "Controllo non completato: riprova tra poco"
    elif publishable:
        publish_text, general_status = "Sì", "Conforme ai controlli automatici"
    else:
        publish_text, general_status = "No", "Correzioni obbligatorie"
    # The report says which wine it is about, also when it comes from the archive.
    names = [str((item.get("evidence") or {}).get("wine_name") or "") for item in report["results"]
             if item.get("rule_id") == "QRF-CORE-001"]
    wine_html = f"<div class='p'>Vino: <b>{esc(names[0])}</b></div>" if names and names[0] else ""
    todo_html = f"<div class='p'>Da completare: {esc(', '.join(todo))}.</div>" if todo and missing is not None else ""
    if archived:
        todo_html = f"<div class='p'>{ARCHIVE_NOTE}</div>"
    return f"""
    <style>
      .ceGrid{{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:12px;margin:14px 0}}
      .ceMetric{{padding:16px;border:1px solid var(--border);border-radius:14px;background:var(--card)}}
      .ceMetric b{{font-size:26px;display:block}}
      .ceTable{{width:100%;border-collapse:collapse;background:var(--card)}}
      .ceTable th,.ceTable td{{border:1px solid var(--border);padding:12px;text-align:left;vertical-align:top;overflow-wrap:break-word}}
      .ceBadge{{display:inline-block;padding:5px 9px;border-radius:999px;font-weight:800;font-size:12px;white-space:nowrap}}
      .ceBadge.ok{{background:#dcfce7;color:#166534}}.ceBadge.warn{{background:#fef3c7;color:#92400e}}.ceBadge.err{{background:#fee2e2;color:#991b1b}}
      .ceRule{{font-size:12px;color:var(--muted);margin-top:4px}}
      .ceSource{{display:grid;gap:3px;margin-bottom:8px}}.ceSource span{{font-size:12px;color:var(--muted)}}
      .ceTech{{margin-top:14px}}.ceTech summary{{cursor:pointer;font-weight:800}}
      .ceProof{{padding:12px 0;border-bottom:1px solid var(--border)}}
      .ceEvidence{{margin:6px 0 0;display:grid;grid-template-columns:minmax(110px,auto) minmax(0,1fr);gap:4px 8px}}
      .ceEvidence dt{{font-weight:700}}.ceEvidence dd{{margin:0;overflow-wrap:anywhere}}
      @media(max-width:900px){{
        .ceTable,.ceTable tbody,.ceTable tr{{display:block}}.ceTable thead{{display:none}}
        .ceTable tr{{border:1px solid rgba(2,8,23,.12);border-radius:14px;padding:6px 12px;margin-top:12px}}
        .ceTable td{{display:grid;grid-template-columns:92px minmax(0,1fr);gap:10px;border:0;padding:7px 0}}
        .ceTable td::before{{content:attr(data-title);font-size:12px;font-weight:800;color:var(--muted)}}
        .ceTable td > .ceBadge{{justify-self:start}}
      }}
      @media(max-width:560px){{
        .ceGrid{{grid-template-columns:1fr;gap:0}}
        .ceMetric{{display:flex;justify-content:space-between;align-items:center;gap:12px;padding:8px 0}}
      }}
    </style>
    <div class='card'>
      <div class='h1'>Report di conformità</div>
      {wine_html}
      <div class='p'>Verifica automatica leggibile e motivata. Il risultato supporta la revisione umana e non costituisce certificazione automatica.</div>
      <div class='ceGrid'>
        <div class='ceMetric'><span>Pubblicabile</span><b>{publish_text}</b></div>
        <div class='ceMetric'><span>Dati da completare</span><b>{len(todo) if missing is not None else "—"}</b></div>
        <div class='ceMetric'><span>{'Avvisi' if archived else 'Suggerimenti'}</span><b>{len(publication_warnings(report, problems))}</b></div>
      </div>
      <div class='p'><b>Stato generale: {esc(general_status)}</b></div>
      {todo_html}
      {date_html}
    </div>
    <div class='card' style='margin-top:14px'>
      <div class='h2'>Esiti motivati</div>
      <table class='ceTable'>
        <thead><tr><th>Esito</th><th>Controllo</th><th>Motivo</th><th>Cosa fare</th><th>Fonte e contesto</th></tr></thead>
        <tbody>{''.join(rows)}</tbody>
      </table>
      <details class='ceTech'><summary>Evidenza e dettagli tecnici (per l’assistenza)</summary>
        <div class='ceRule'>Completezza {score}/100 · versione motore {esc(str(report.get('engine_version') or ''))} · catalogo regole {esc(str(report.get('catalog_version') or ''))} · base conoscenza {esc(str(report.get('knowledge_version') or ''))}</div>
        {''.join(proofs)}
      </details>
    </div>
    """


@router.get("/app/wine/{wine_id}/compliance-report", response_class=HTMLResponse)
def compliance_report(request: Request, wine_id: int):
    user = require_any_role(request, ("admin", "studio", "winery"))
    payload = _load_payload(wine_id, user)
    report = run_explainable_wine_compliance(payload)
    body = _report_html(report, missing=saved_missing_fields(wine_id))
    return HTMLResponse(page(
        title="Report di conformità",
        subtitle="Esito motivato della verifica corrente",
        body_html=body,
        user_email=str(user.get("email") or ""),
        role=str(user.get("role") or ""),
        credits=user.get("credits") if isinstance(user.get("credits"), dict) else None,
    ))


def _may_publish(user: dict, wine_id: int) -> bool:
    """The same rule of the publish route; no promise when it cannot be checked."""
    try:
        with pg() as conn:
            with conn.cursor(row_factory=dict_row) as cur:
                return bool(_can_publish(user, _load_wine(cur, int(wine_id)), cur))
    except Exception:
        logger.exception("Permesso di pubblicare non verificabile wine_id=%s", wine_id)
        return False


@router.get("/api/wines/{wine_id}/compliance-report", response_class=JSONResponse)
def compliance_report_api(request: Request, wine_id: int):
    user = require_any_role(request, ("admin", "studio", "winery"))
    payload = _load_payload(wine_id, user)
    report = run_explainable_wine_compliance(payload)
    missing = saved_missing_fields(wine_id)
    problems = publication_problems(report, missing or [])
    return JSONResponse({
        **report,
        # Null when the gate cannot be read: the page then says that the check is not available.
        "mandatory_missing": None if missing is None else mandatory_missing(problems),
        "suggestions": len(publication_warnings(report, problems)),
        "can_publish": _may_publish(user, wine_id),
    })
