from __future__ import annotations

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, JSONResponse

from qrfacile_app.auth_core import require_any_role
from qrfacile_app.guided_flow import saved_missing_fields
from qrfacile_app.services.wine_compliance_advisor import build_compliance_advice
from qrfacile_app.services.wine_compliance_explainability import run_explainable_wine_compliance
from qrfacile_app.ui_shell import esc, page
from qrfacile_app.wine_compliance_engine_ui import _load_payload

router = APIRouter(tags=["wine-compliance-advisor"])


# Words for the codes of the advisor: a code without words is shown only among the technical details.
_PRIORITIES = {"BLOCKING": "Da correggere", "HIGH": "Importante", "MEDIUM": "Da controllare", "INFO": "Facoltativo"}
_FIELDS = {"wine": "Nome del vino", "ingredients": "Ingredienti", "allergens": "Allergeni",
           "nutrition": "Valori nutrizionali", "recycle": "Riciclabilità"}


def _advisor_html(wine_id: int, advice: dict, wine_name: str = "") -> str:
    rows, codes = [], []
    for item in advice.get("actions") or []:
        priority, field = str(item.get("priority") or ""), str(item.get("field") or "")
        codes.append(f"<li>{esc(str(item.get('title') or ''))}: {esc(str(item.get('rule_id') or '—'))} · {esc(priority or '—')} · {esc(field or '—')}</li>")
        rows.append(f"""
        <tr role='row'>
          <td role='cell' data-title='Priorità'><span class='caPriority {esc(priority.lower())}'>{esc(_PRIORITIES.get(priority, "Da controllare"))}</span></td>
          <td role='cell' data-title='Controllo'><b>{esc(str(item.get('title') or ''))}</b></td>
          <td role='cell' data-title='Motivo'>{esc(str(item.get('reason') or ''))}</td>
          <td role='cell' data-title='Azione'>{esc(str(item.get('action') or ''))}</td>
          <td role='cell' data-title='Campo'>{esc(_FIELDS.get(field.split(".")[0], "—"))}</td>
          <td role='cell' data-title='Stima'>{esc(str(item.get('estimated_minutes') or 0))} min</td>
        </tr>
        """)
    if not rows:
        rows.append("<tr><td colspan='6'>Nessuna azione richiesta. I controlli correnti risultano superati.</td></tr>")

    next_action = advice.get("next_action") or {}
    next_html = (
        f"<b>{esc(str(next_action.get('title') or ''))}</b><span>{esc(str(next_action.get('action') or ''))}</span>"
        if next_action else
        "<b>Niente da correggere</b><span>I controlli automatici non chiedono altro.</span>"
    )

    wine_html = f"nel vino <b>{esc(wine_name)}</b>" if wine_name else "in questo vino"
    codes_html = (
        f"<details class='caTech'><summary>Dettagli tecnici (per l’assistenza)</summary><ul>{''.join(codes)}</ul></details>" if codes else ""
    )
    return f"""
    <style>
      .caGrid{{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:12px;margin:16px 0}}
      .caMetric{{padding:16px;border:1px solid var(--border);border-radius:16px;background:var(--card)}}
      .caMetric b{{display:block;font-size:28px;margin-top:5px}}
      .caNext{{display:grid;gap:5px;padding:16px;border-left:5px solid #b91c1c;background:var(--card);border-radius:14px}}
      .caNext span{{color:var(--muted)}}
      .caTable{{width:100%;border-collapse:collapse;background:var(--card)}}
      .caTable th,.caTable td{{border:1px solid var(--border);padding:10px;text-align:left;vertical-align:top}}
      .caPriority{{display:inline-flex;padding:5px 8px;border-radius:999px;font-size:11px;font-weight:900}}
      .caPriority.blocking{{background:#fee2e2;color:#991b1b}}.caPriority.high{{background:#ffedd5;color:#9a3412}}
      .caPriority.medium{{background:#fef3c7;color:#92400e}}.caPriority.info{{background:#e0f2fe;color:#075985}}
      .caTech{{margin-top:14px;font-size:13px;overflow-wrap:anywhere}}.caTech summary{{cursor:pointer;font-weight:800}}
      /* Small screens: one box for each thing to do, so that the action is always in sight. */
      @media(max-width:900px){{
        .caGrid{{grid-template-columns:repeat(2,1fr)}}
        .caTable,.caTable tbody,.caTable tr,.caTable td{{display:block}}.caTable thead{{display:none}}
        .caTable tr{{border:1px solid rgba(2,8,23,.12);border-radius:14px;padding:6px 12px;margin-top:12px}}
        .caTable td{{border:0;padding:7px 0;overflow-wrap:anywhere}}.caTable td[data-title]{{display:grid;grid-template-columns:80px minmax(0,1fr);gap:10px;justify-items:start}}
        .caTable td[data-title]::before{{content:attr(data-title);font-size:12px;font-weight:800;color:var(--muted)}}
      }}
    </style>
    <div class='card'>
      <div class='h1'>Piano di correzione</div>
      <div class='p'>Che cosa sistemare {wine_html}, in ordine di importanza. Le priorità derivano dai controlli automatici e non sostituiscono la revisione professionale.</div>
      <div class='caGrid'>
        <div class='caMetric'><span>Controlli superati</span><b>{int(advice.get('completion_percent') or 0)}%</b></div>
        <div class='caMetric'><span>Cose da fare</span><b>{int(advice.get('total_actions') or 0)}</b></div>
        <div class='caMetric'><span>Da correggere</span><b>{int((advice.get('priority_counts') or {}).get('BLOCKING') or 0)}</b></div>
        <div class='caMetric'><span>Tempo stimato</span><b>{int(advice.get('estimated_total_minutes') or 0)} min</b></div>
      </div>
      <div class='caNext'>{next_html}</div>
      <div class='row' style='margin-top:14px'>
        <a class='btn' href='/app/wine/{int(wine_id)}/compliance-report'>Report di conformità</a>
        <a class='btn' href='/app/wine/{int(wine_id)}/compliance-replays'>Storico verifiche</a>
      </div>
    </div>
    <div class='card' style='margin-top:14px'>
      <div class='h2'>Piano operativo ordinato</div>
      <table class='caTable' role='table'>
        <thead><tr><th>Priorità</th><th>Controllo</th><th>Motivo</th><th>Azione</th><th>Campo</th><th>Stima</th></tr></thead>
        <tbody>{''.join(rows)}</tbody>
      </table>
      {codes_html}
    </div>
    """


@router.get("/api/wines/{wine_id}/compliance-advice", response_class=JSONResponse)
def compliance_advice_api(request: Request, wine_id: int):
    user = require_any_role(request, ("admin", "studio", "winery"))
    payload = _load_payload(wine_id, user)
    report = run_explainable_wine_compliance(payload)
    return JSONResponse(build_compliance_advice({**report, "publication_missing": saved_missing_fields(wine_id)}))


@router.get("/app/wine/{wine_id}/compliance-advisor", response_class=HTMLResponse)
def compliance_advisor_page(request: Request, wine_id: int):
    user = require_any_role(request, ("admin", "studio", "winery"))
    payload = _load_payload(wine_id, user)
    report = run_explainable_wine_compliance(payload)
    advice = build_compliance_advice({**report, "publication_missing": saved_missing_fields(wine_id)})
    return HTMLResponse(
        page(
            title="Piano di correzione",
            subtitle="Che cosa sistemare, in ordine di importanza",
            body_html=_advisor_html(wine_id, advice, str((payload.get("wine") or {}).get("wine_name") or "").strip()),
            user_email=str(user.get("email") or ""),
            role=str(user.get("role") or ""),
            credits=user.get("credits") if isinstance(user.get("credits"), dict) else None,
        )
    )
