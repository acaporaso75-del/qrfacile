from __future__ import annotations

import logging
from datetime import datetime

from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from qrfacile_app.ai_registry_ui import RISK_NAMES
from qrfacile_app.audit_core import write_audit_event
from qrfacile_app.auth_core import require_any_role
from qrfacile_app.csrf_core import require_csrf_or_same_origin
from qrfacile_app.csrf_core import csrf_input
from qrfacile_app.module_plans import ROME
from qrfacile_app.services.ai_review_service import (
    VALID_REVIEW_DECISIONS,
    list_pending_ai_reviews,
    review_ai_output_record,
)
from qrfacile_app.ui_shell import esc

router = APIRouter(prefix="/admin/compliance", tags=["ai-review"])
logger = logging.getLogger("qrfacile.ai_review")


def _date(value) -> str:
    return value.astimezone(ROME).strftime("%d/%m/%Y alle %H:%M") if isinstance(value, datetime) else str(value or "")


@router.get("/ai-review", response_class=HTMLResponse)
def ai_review_queue(request: Request):
    require_any_role(request, ("admin",))
    try:
        records = list_pending_ai_reviews()
    except Exception:
        logger.exception("Impossibile caricare la coda di revisione AI")
        raise HTTPException(status_code=503, detail="Schema compliance non disponibile")

    rows = []
    for item in records:
        personal = "Sì" if item.get("contains_personal_data") else "No"
        record_id = int(item["id"])
        risk = str(item.get("risk_classification") or "")
        approve_control = (
            '<span title="Gli output proibiti non possono essere approvati">Approvazione non consentita</span>'
            if risk == "prohibited"
            else '<button name="decision" value="approved" type="submit">Approva</button>'
        )
        rows.append(f"""
        <tr role="row">
          <td role="cell" data-label="ID">{record_id}</td><td role="cell" data-label="Data">{esc(_date(item.get('created_at')))}</td><td role="cell" data-label="Caso d’uso">{esc(str(item.get('use_case') or ''))}</td>
          <td role="cell" data-label="Modello">{esc(str(item.get('provider') or ''))} / {esc(str(item.get('model') or ''))}</td><td role="cell" data-label="Rischio">{esc(RISK_NAMES.get(risk, risk))}</td>
          <td role="cell" data-label="Dati personali">{personal}</td>
          <td role="cell" data-label="Azione">
            <form method="post" action="/admin/compliance/ai-review/{record_id}" style="display:flex;flex-wrap:wrap;gap:8px">
              {csrf_input(request)}
              {approve_control}
              <button name="decision" value="rejected" type="submit">Rifiuta</button>
            </form>
          </td>
        </tr>
        """)

    table_rows = "".join(rows) or '<tr><td colspan="7">Nessun output AI in attesa.</td></tr>'
    # I ruoli espliciti servono ai lettori di schermo quando sul telefono la tabella diventa un elenco di schede.
    headers = "".join(f'<th role="columnheader">{name}</th>' for name in (
        "ID", "Data", "Caso d’uso", "Modello", "Rischio", "Dati personali", "Azione"))
    html = f"""<!doctype html><html lang="it"><head><meta charset="utf-8">
    <meta name="viewport" content="width=device-width,initial-scale=1"><title>Revisione AI</title>
    <style>body{{font-family:Arial;padding:28px;background:#f5f7fa}}table{{width:100%;border-collapse:collapse;background:white}}th,td{{padding:12px;border:1px solid #ddd;text-align:left}}button{{padding:8px 12px}}
    /* Sul telefono ogni riga diventa una scheda: tutto resta dentro lo schermo. */
    @media(max-width:800px){{body{{padding:16px}}table,tbody,tr,td{{display:block}}thead{{position:absolute;width:1px;height:1px;overflow:hidden;clip-path:inset(50%)}}
    tr{{margin-bottom:14px;border:1px solid #ddd}}td{{border:0;padding:8px 12px;overflow-wrap:anywhere}}td[data-label]::before{{content:attr(data-label);display:block;font-size:13px;font-weight:700;color:#475569}}button{{min-height:44px;padding:10px 18px}}}}</style>
    </head><body><h1>Revisione umana output AI</h1><p>La pubblicazione resta vietata finché lo stato non è approvato.</p>
    <table role="table"><thead role="rowgroup"><tr role="row">{headers}</tr></thead>
    <tbody role="rowgroup">{table_rows}</tbody></table></body></html>"""
    return HTMLResponse(html)


@router.post("/ai-review/{record_id}")
def review_ai_output(request: Request, record_id: int, decision: str = Form(...)):
    require_csrf_or_same_origin(request)
    user = require_any_role(request, ("admin",))
    if decision not in VALID_REVIEW_DECISIONS:
        raise HTTPException(status_code=422, detail="Decisione non valida")

    try:
        row = review_ai_output_record(
            record_id=record_id,
            reviewer_user_id=int(user["id"]),
            decision=decision,
        )
    except ValueError as exc:
        if str(exc) == "prohibited_risk_cannot_be_approved":
            raise HTTPException(status_code=422, detail="Un output classificato come proibito non può essere approvato")
        raise HTTPException(status_code=422, detail="Decisione non valida")

    if not row:
        raise HTTPException(status_code=404, detail="Record non trovato o già revisionato")

    write_audit_event(
        action=f"ai_output_{decision}",
        resource_type="ai_usage_log",
        resource_id=record_id,
        actor=user,
        request=request,
    )
    return RedirectResponse("/admin/compliance/ai-review", status_code=303)
