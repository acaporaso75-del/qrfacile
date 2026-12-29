from __future__ import annotations

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from psycopg.rows import dict_row

from qrfacile_app.auth_core import require_any_role
from qrfacile_app.db import pg
from qrfacile_app.guided_flow import other_results, problems_by_data, publication_problems, publication_warnings
from qrfacile_app.publish_routes import _can_publish, _load_wine, _publication_missing_fields
from qrfacile_app.services.wine_compliance_explainability import run_explainable_wine_compliance
from qrfacile_app.ui_shell import esc
from qrfacile_app.wine_compliance_engine_ui import _load_payload
from qrfacile_app.wine_hub_ui import wine_hub

router = APIRouter(tags=["wine-compliance-center"])


def _data_line(name: str, found: list[dict]) -> dict:
    if len(found) == 1:
        label = found[0]["label"]
        return {"status": "error", "title": label[:1].upper() + label[1:],
                "explanation": found[0]["detail"] or "Dato obbligatorio non ancora inserito."}
    return {"status": "error", "title": name, "explanation": "Da completare: " + ", ".join(p["label"] for p in found) + "."}


def _compact_compliance_html(
    report: dict, wine_id: int, missing: list[str] | None = None, can_publish: bool = True
) -> str:
    """``missing`` comes from the publish gate: the box must never contradict it."""
    problems = publication_problems(report, missing or [])
    # Counted as in the page of the data and in the report: one line for each data to complete.
    blocking = [_data_line(name, found) for name, found in problems_by_data(problems).items()]
    blocking += [{**item, "status": "error"} for item in other_results(report, problems, "ERROR") if not item.get("blocking")]
    advice = [{"status": "warning", "title": w["label"], "explanation": w["detail"]} for w in publication_warnings(report, problems)]

    publishable = bool(report.get("publishable")) and not problems
    score = int(report.get("score") or 0)
    errors = len(blocking)
    warnings = len(advice)
    passes = int((report.get("counts") or {}).get("PASS") or 0)

    state_class = "ok" if publishable else "blocked"
    if not publishable:
        state_title = "Pubblicazione bloccata"
        state_text = "Completa i dati indicati prima di pubblicare."
    elif can_publish:
        state_title = "Pubblicazione consentita"
        state_text = "Tutti i dati obbligatori sono presenti."
    else:
        state_title = "Dati obbligatori completi"
        state_text = "La pubblicazione spetta alla cantina."

    # Everything that blocks is shown; advice only fills the first three rows.
    priority = blocking + advice[:max(0, 3 - len(blocking))]

    if priority:
        issues = "".join(
            f"""
            <li>
              <span class='wineComplianceIssueStatus {item['status']}'>{'Da completare' if item['status'] == 'error' else 'Da verificare'}</span>
              <div>
                <b>{esc(item.get('title') or item.get('rule_id') or 'Controllo')}</b>
                <span>{esc(item.get('explanation') or '')}</span>
              </div>
            </li>
            """
            for item in priority
        )
    else:
        issues = "<li><div><b>Nessuna criticità prioritaria</b><span>I controlli correnti non richiedono correzioni immediate.</span></div></li>"

    return f"""
    <section class='card wineComplianceCenter {state_class}' aria-labelledby='wine-compliance-title'>
      <div class='wineComplianceHead'>
        <div>
          <div class='wineHubSmallLabel'>Dati obbligatori</div>
          <div class='h2' id='wine-compliance-title'>Stato normativo del lotto</div>
          <div class='p'>Cosa è a posto e cosa manca, con il collegamento per correggere.</div>
        </div>
        <div class='wineComplianceActions'>
          <a class='btn' href='/app/wine/{int(wine_id)}/compliance-advisor'>Piano di correzione</a>
          <a class='btn' href='/app/wine/{int(wine_id)}/compliance-replays'>Storico verifiche</a>
          <a class='btn' href='/app/wine/{int(wine_id)}/compliance-report'>Report di conformità</a>
        </div>
      </div>

      <div class='wineComplianceGrid'>
        <div class='wineComplianceScore'>
          <span>Completezza</span>
          <b>{score}<small>/100</small></b>
          <div class='wineComplianceBar' role='progressbar' aria-label='Completezza dei dati obbligatori' aria-valuemin='0' aria-valuemax='100' aria-valuenow='{score}'>
            <i style='width:{max(0, min(score, 100))}%'></i>
          </div>
        </div>
        <div class='wineComplianceDecision'>
          <span class='wineComplianceDecisionBadge'>{esc(state_title)}</span>
          <b>{errors} errori · {warnings} avvisi · {passes} controlli superati</b>
          <p>{esc(state_text)}</p>
          <small title="Engine {esc(str(report.get('engine_version') or ''))} · catalogo {esc(str(report.get('catalog_version') or ''))} · knowledge {esc(str(report.get('knowledge_version') or ''))}">Controllo aggiornato alle regole in vigore</small>
        </div>
      </div>

      <ul class='wineComplianceIssues'>{issues}</ul>

      <style>
        .wineComplianceCenter{{margin-top:18px;border-left:6px solid #0f766e}}
        .wineComplianceCenter.blocked{{border-left-color:#b91c1c}}
        .wineComplianceHead{{display:flex;justify-content:space-between;gap:18px;align-items:flex-start;flex-wrap:wrap}}
        .wineComplianceActions{{display:flex;gap:8px;flex-wrap:wrap}}
        .wineComplianceGrid{{display:grid;grid-template-columns:minmax(220px,.75fr) minmax(280px,1.25fr);gap:16px;margin-top:18px}}
        .wineComplianceScore,.wineComplianceDecision{{border:1px solid rgba(2,8,23,.08);border-radius:20px;padding:18px;background:rgba(255,255,255,.72)}}
        .wineComplianceScore>span{{display:block;color:#64748b;font-size:12px;font-weight:900;text-transform:uppercase;letter-spacing:.06em}}
        .wineComplianceScore>b{{display:block;font-size:42px;line-height:1;margin:12px 0}}
        .wineComplianceScore small{{font-size:16px;color:#64748b}}
        .wineComplianceBar{{height:10px;border-radius:999px;background:#e2e8f0;overflow:hidden}}
        .wineComplianceBar i{{display:block;height:100%;border-radius:999px;background:#0f766e}}
        .blocked .wineComplianceBar i{{background:#b91c1c}}
        .wineComplianceDecisionBadge{{display:inline-flex;padding:7px 11px;border-radius:999px;background:#dcfce7;color:#166534;font-size:12px;font-weight:900;text-transform:uppercase}}
        .blocked .wineComplianceDecisionBadge{{background:#fee2e2;color:#991b1b}}
        .wineComplianceDecision b{{display:block;margin-top:14px}}
        .wineComplianceDecision p{{margin:7px 0;color:#475569}}
        .wineComplianceDecision small{{color:#64748b}}
        .wineComplianceIssues{{list-style:none;padding:0;margin:16px 0 0;display:grid;gap:10px}}
        .wineComplianceIssues li{{display:flex;gap:12px;align-items:flex-start;border-top:1px solid rgba(2,8,23,.07);padding-top:12px}}
        .wineComplianceIssues li div{{display:grid;gap:3px}}
        .wineComplianceIssues li span:not(.wineComplianceIssueStatus){{color:#64748b;font-size:13px}}
        .wineComplianceIssueStatus{{display:inline-flex;min-width:72px;justify-content:center;padding:5px 8px;border-radius:999px;font-size:11px;font-weight:900}}
        .wineComplianceIssueStatus.error{{background:#fee2e2;color:#991b1b}}
        .wineComplianceIssueStatus.warning{{background:#fef3c7;color:#92400e}}
        @media(max-width:760px){{.wineComplianceGrid{{grid-template-columns:1fr}}}}
      </style>
    </section>
    """


@router.get("/app/wine/{wine_id}", response_class=HTMLResponse)
def wine_hub_with_compliance(request: Request, wine_id: int, tab: str | None = None):
    user = require_any_role(request, ("winery", "studio", "admin"))
    base_response = wine_hub(request, wine_id, tab)
    if isinstance(base_response, RedirectResponse):
        return base_response

    payload = _load_payload(int(wine_id), user)
    report = run_explainable_wine_compliance(payload)
    # The very same checks of the publish route, read-only.
    with pg() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            missing = _publication_missing_fields(cur, int(wine_id))
            can_publish = _can_publish(user, _load_wine(cur, int(wine_id)), cur)
    compliance_html = _compact_compliance_html(report, int(wine_id), missing, can_publish)

    html = base_response.body.decode(base_response.charset or "utf-8")
    marker = '<div class="card wineHubActionBar">'
    if marker in html:
        html = html.replace(marker, compliance_html + marker, 1)
    else:
        html = html.replace("</section>", compliance_html + "</section>", 1)

    return HTMLResponse(html, status_code=base_response.status_code)
