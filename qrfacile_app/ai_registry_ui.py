from __future__ import annotations

import html
import json

from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from qrfacile_app.audit_core import write_audit_event
from qrfacile_app.auth_core import require_any_role
from qrfacile_app.csrf_core import require_csrf_or_same_origin
from qrfacile_app.services.ai_registry_service import list_ai_systems, upsert_ai_system

router = APIRouter(prefix="/admin/compliance", tags=["ai-registry"])

# Parole mostrate al posto dei valori salvati, che restano quelli del servizio.
RISK_NAMES = {"minimal": "Minimo", "limited": "Limitato", "high": "Alto", "prohibited": "Vietato"}
STATUS_NAMES = {
    "draft": "Bozza", "assessment": "In valutazione", "approved": "Approvato", "suspended": "Sospeso", "retired": "Ritirato",
}
COLUMNS = (
    "Chiave", "Nome", "Fornitore/modello", "Rischio", "Stato", "Supervisione", "Pubblicazione automatica", "DPA",
)


def _esc(value) -> str:
    return html.escape(str(value or ""), quote=True)


def _split_values(value: str) -> list[str]:
    return [item.strip() for item in value.split(",") if item.strip()]


def _name(names: dict[str, str], value) -> str:
    return names.get(str(value or ""), str(value or ""))


def _options(names: dict[str, str], selected: str) -> str:
    return "".join(
        f'<option value="{value}"{" selected" if value == selected else ""}>{name}</option>' for value, name in names.items()
    )


@router.get("/ai-systems", response_class=HTMLResponse)
def ai_system_registry_page(request: Request):
    require_any_role(request, ("admin",))
    systems = list_ai_systems()

    rows = []
    for item in systems:
        values = (
            _esc(item.get("system_key")),
            _esc(item.get("name")),
            f"{_esc(item.get('provider'))} / {_esc(item.get('model'))}",
            _esc(_name(RISK_NAMES, item.get("risk_classification"))),
            _esc(_name(STATUS_NAMES, item.get("status"))),
            *("Sì" if item.get(key) else "No" for key in ("human_oversight_required", "auto_publish_allowed", "dpa_verified")),
        )
        cells = "".join(f'<td role="cell" data-label="{name}">{value}</td>' for name, value in zip(COLUMNS, values, strict=True))
        rows.append(f'<tr role="row">{cells}</tr>')

    table_rows = "".join(rows) or '<tr><td colspan="8">Nessun sistema AI registrato.</td></tr>'
    # I ruoli espliciti servono ai lettori di schermo quando sul telefono la tabella diventa un elenco di schede.
    headers = "".join(f'<th role="columnheader">{name}</th>' for name in COLUMNS)
    # «Approvato» non si sceglie qui, come prima.
    risks = _options(RISK_NAMES, "limited")
    statuses = _options({key: name for key, name in STATUS_NAMES.items() if key != "approved"}, "draft")
    return HTMLResponse(
        f"""<!doctype html>
<html lang="it"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>QRFACILE · Registro sistemi AI</title><link rel="stylesheet" href="/static/app.css">
<style>
body{{background:#f5f7fa}} .wrap{{max-width:1200px;margin:0 auto;padding:28px}}
table{{width:100%;border-collapse:collapse;background:#fff}} th,td{{padding:10px;border:1px solid #ddd;text-align:left}}
.grid{{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px}} label{{display:grid;gap:5px;font-weight:700}}
input,textarea,select{{padding:10px;border:1px solid #bbb;border-radius:8px}} textarea{{min-height:90px}} .full{{grid-column:1/-1}}
.grid label:has(input[type=checkbox]){{display:block}} input[type=checkbox]{{display:inline-block;width:20px;height:20px;margin:0 8px 0 0;padding:0;vertical-align:-5px}}
@media(max-width:800px){{.grid{{grid-template-columns:1fr}}.full{{grid-column:auto}}
/* Sul telefono ogni riga diventa una scheda: tutto resta dentro lo schermo. */
table,tbody,tr,td{{display:block}}thead{{position:absolute;width:1px;height:1px;overflow:hidden;clip-path:inset(50%)}}
tr{{margin-bottom:14px;border:1px solid #ddd}}td{{border:0;padding:8px 12px;overflow-wrap:anywhere}}
td[data-label]::before{{content:attr(data-label);display:block;font-size:13px;font-weight:700;color:#475569}}}}
</style></head><body><main class="wrap">
<h1>Registro dei sistemi AI</h1>
<p>Inventario amministrativo dei casi d’uso AI. I contenuti normativi sensibili richiedono supervisione umana e non possono essere pubblicati automaticamente.</p>
<section class="card"><h2>Registra o aggiorna un sistema</h2>
<form method="post" action="/admin/compliance/ai-systems" class="grid">
<label>Chiave sistema<input name="system_key" required placeholder="es. ingredient_assistant"></label>
<label>Nome<input name="name" required></label>
<label>Fornitore<input name="provider" required></label>
<label>Modello<input name="model" required></label>
<label>Versione modello<input name="model_version"></label>
<label>Classificazione rischio<select name="risk_classification">{risks}</select></label>
<label>Stato<select name="status">{statuses}</select></label>
<label>Giorni di conservazione dei dati<input name="retention_days" type="number" min="0" max="3650"></label>
<label class="full">Descrizione<textarea name="description" required></textarea></label>
<label class="full">Finalità prevista<textarea name="intended_purpose" required></textarea></label>
<label class="full">Procedura supervisione umana<textarea name="human_oversight_procedure" required></textarea></label>
<label class="full">Usi vietati<textarea name="prohibited_uses"></textarea></label>
<label>Utenti interessati<input name="affected_users"></label>
<label>Categorie di dati in ingresso, separate da virgola<input name="input_data_categories"></label>
<label>Categorie di dati in uscita, separate da virgola<input name="output_categories"></label>
<label>Meccanismo trasferimento<input name="transfer_mechanism"></label>
<label><input type="checkbox" name="contains_personal_data"> Contiene dati personali</label>
<label><input type="checkbox" name="special_category_data_allowed"> Ammette categorie particolari</label>
<label><input type="checkbox" name="transparency_notice_required" checked> Informativa trasparenza richiesta</label>
<label><input type="checkbox" name="human_oversight_required" checked> Supervisione umana richiesta</label>
<label title="Richiede una futura procedura separata di approvazione legale e sicurezza"><input type="checkbox" disabled> Pubblicazione automatica non disponibile</label>
<label><input type="checkbox" name="training_data_reuse_allowed"> Riutilizzo dei dati per addestrare l’AI consentito</label>
<label><input type="checkbox" name="dpa_verified"> DPA verificato</label>
<div class="full"><button class="btn btn-primary" type="submit">Salva nel registro</button></div>
</form></section>
<section class="card" style="margin-top:18px"><h2>Sistemi registrati</h2><div style="overflow:auto"><table role="table">
<thead role="rowgroup"><tr role="row">{headers}</tr></thead>
<tbody role="rowgroup">{table_rows}</tbody></table></div></section>
<p style="margin-top:18px"><a class="btn" href="/admin/compliance/ai-review">Coda revisione output AI</a></p>
</main></body></html>"""
    )


@router.post("/ai-systems")
def save_ai_system(
    request: Request,
    system_key: str = Form(...),
    name: str = Form(...),
    description: str = Form(...),
    provider: str = Form(...),
    model: str = Form(...),
    intended_purpose: str = Form(...),
    human_oversight_procedure: str = Form(...),
    model_version: str = Form(""),
    prohibited_uses: str = Form(""),
    affected_users: str = Form(""),
    input_data_categories: str = Form(""),
    output_categories: str = Form(""),
    risk_classification: str = Form("limited"),
    status: str = Form("draft"),
    retention_days: str = Form(""),
    transfer_mechanism: str = Form(""),
    contains_personal_data: str | None = Form(None),
    special_category_data_allowed: str | None = Form(None),
    transparency_notice_required: str | None = Form(None),
    human_oversight_required: str | None = Form(None),
    auto_publish_allowed: str | None = Form(None),
    training_data_reuse_allowed: str | None = Form(None),
    dpa_verified: str | None = Form(None),
):
    require_csrf_or_same_origin(request)
    user = require_any_role(request, ("admin",))
    payload = {
        "system_key": system_key,
        "name": name,
        "description": description,
        "provider": provider,
        "model": model,
        "model_version": model_version or None,
        "intended_purpose": intended_purpose,
        "human_oversight_procedure": human_oversight_procedure,
        "prohibited_uses": prohibited_uses,
        "affected_users": affected_users,
        "input_data_categories": _split_values(input_data_categories),
        "output_categories": _split_values(output_categories),
        "risk_classification": risk_classification,
        "status": status,
        "retention_days": retention_days.strip() or None,
        "transfer_mechanism": transfer_mechanism or None,
        "contains_personal_data": contains_personal_data is not None,
        "special_category_data_allowed": special_category_data_allowed is not None,
        "transparency_notice_required": transparency_notice_required is not None,
        "human_oversight_required": human_oversight_required is not None,
        "auto_publish_allowed": auto_publish_allowed is not None,
        "training_data_reuse_allowed": training_data_reuse_allowed is not None,
        "dpa_verified": dpa_verified is not None,
        "metadata": {"source": "admin_ui", "schema_version": 1},
    }
    row = upsert_ai_system(payload=payload, actor_user_id=int(user["id"]))
    write_audit_event(
        action="ai_system_registry_upserted",
        resource_type="ai_system_registry",
        resource_id=int(row["id"]),
        actor=user,
        request=request,
        metadata={"system_key": system_key, "status": status, "risk_classification": risk_classification},
    )
    return RedirectResponse("/admin/compliance/ai-systems", status_code=303)
