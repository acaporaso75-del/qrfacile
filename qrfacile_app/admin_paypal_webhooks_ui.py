from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from psycopg.rows import dict_row

from qrfacile_app.admin_customer_ui import ENVIRONMENTS
from qrfacile_app.auth_core import require_any_role
from qrfacile_app.csrf_core import require_csrf_or_same_origin
from qrfacile_app.db import pg
from qrfacile_app.ui_shell import esc, page, pill, top_actions
from qrfacile_app.wine_compliance_engine_ui import italian_datetime


router = APIRouter()
_RESOLUTIONS = {"resolved_external", "false_positive"}
_RESOLUTION_LABELS = {"resolved_external": "Risolto su PayPal", "false_positive": "Falso positivo"}
_EVENTS = {
    "PAYMENT.CAPTURE.COMPLETED": "Pagamento incassato",
    "PAYMENT.CAPTURE.PENDING": "Pagamento in attesa",
    "PAYMENT.CAPTURE.DENIED": "Pagamento rifiutato",
    "PAYMENT.CAPTURE.REFUNDED": "Pagamento rimborsato",
    "PAYMENT.CAPTURE.REVERSED": "Pagamento ripreso da PayPal",
    "CHECKOUT.PAYMENT-APPROVAL.REVERSED": "Approvazione del pagamento annullata",
    "CUSTOMER.DISPUTE.CREATED": "Contestazione aperta da un cliente",
}
_REASONS = {
    "order_not_found": "nessun ordine corrispondente in QRFacile",
    "order_conditions_unavailable": "l'ordine non si può completare da solo",
    "capture_mismatch": "il pagamento non corrisponde all'ordine, oppure l'ordine non si poteva più pagare",
    "payment_state_requires_review": "da controllare a mano su PayPal",
}


def _status(value: object, reviewed_at: object) -> str:
    status = str(value or "").strip().lower()
    if reviewed_at:
        return pill("Gestito", "green")
    if status in {"manual_review", "failed"}:
        return pill("Da verificare", "warn")
    if status == "processed":
        return pill("Elaborato", "green")
    if status == "verified":
        return pill("Ricevuto", "muted")
    if status == "ignored":
        return pill("Nessuna azione", "muted")
    return pill(status or "-", "muted")


@router.get("/admin/paypal-webhooks", response_class=HTMLResponse)
def paypal_webhooks_page(request: Request, view: str = "open"):
    user = require_any_role(request, ("admin",))
    selected = view if view in {"open", "resolved", "all"} else "open"

    with pg() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                """
                SELECT e.id, e.event_type, e.payment_environment,
                       e.verification_status, e.order_id,
                       e.failure_code, e.received_at, e.reviewed_at,
                       e.review_resolution
                FROM paypal_webhook_events e
                WHERE %s = 'all'
                   OR (%s = 'open'
                       AND e.verification_status IN ('manual_review','failed')
                       AND e.reviewed_at IS NULL)
                   OR (%s = 'resolved' AND e.reviewed_at IS NOT NULL)
                ORDER BY e.received_at DESC, e.id DESC
                LIMIT 200
                """,
                (selected, selected, selected),
            )
            rows = cur.fetchall() or []

    cards = []
    for row in rows:
        environment = str(row.get("payment_environment") or "unknown")
        review_form = ""
        if not row.get("reviewed_at") and row.get("verification_status") in {"manual_review", "failed"}:
            review_form = f"""
            <form method="post" action="/admin/paypal-webhooks/{int(row['id'])}/review"
                  style="display:grid;gap:8px;margin-top:12px">
              <label>Esito revisione
                <select name="resolution" required>
                  <option value="resolved_external">Risolto su PayPal</option>
                  <option value="false_positive">Falso positivo</option>
                </select>
              </label>
              <label>Nota operativa
                <textarea name="notes" maxlength="1000" required></textarea>
              </label>
              <button class="btn btn-primary" type="submit">Registra revisione</button>
            </form>
            """
        cards.append(
            f"""
            <article class="card" style="margin-top:12px">
              <div class="row" style="justify-content:space-between">
                <strong>{esc(_EVENTS.get(row.get('event_type'), 'Altro avviso di PayPal'))}</strong>
                {_status(row.get('verification_status'), row.get('reviewed_at'))}
              </div>
              <p class="muted">Caso interno {int(row['id'])} · pagamento: {esc(ENVIRONMENTS.get(environment, environment))}</p>
              <p class="muted">Nome dell'avviso su PayPal: {esc(row.get('event_type') or '-')}</p>
              <p>Ordine interno: {esc(str(row.get('order_id') or '-'))}</p>
              <p>Motivo: {esc(_REASONS.get(row.get('failure_code'), row.get('failure_code') or '-'))}</p>
              <p class="muted">Ricevuto: {esc(italian_datetime(row.get('received_at')))}</p>
              {f"<p>Revisione: {esc(_RESOLUTION_LABELS.get(row.get('review_resolution'), row.get('review_resolution') or '-'))}</p>" if row.get('reviewed_at') else ''}
              {review_form}
            </article>
            """
        )

    actions = top_actions(
        ("/admin/paypal-webhooks?view=open", "Aperti"),
        ("/admin/paypal-webhooks?view=resolved", "Gestiti"),
        ("/admin/paypal-webhooks?view=all", "Tutti"),
        ("/admin", "Admin"),
    )
    guidance = """
    <div class="note" role="note">
      La revisione non esegue rimborsi e non modifica ordini o crediti. Lasciare il caso aperto
      finché la soluzione su PayPal o il falso positivo non sono documentati.
    </div>
    """
    body = guidance + (
        "".join(cards) or '<div class="card" style="margin-top:14px"><p>Nessun evento in questa vista.</p></div>'
    )
    return HTMLResponse(page(
        title="QRFACILE · Eventi PayPal",
        subtitle="Avvisi di PayPal da controllare",
        body_html=body,
        actions_html=actions,
        role="admin",
        user_email=user.get("email", ""),
        credits=None,
    ))


@router.post("/admin/paypal-webhooks/{event_id}/review")
def review_paypal_webhook(
    request: Request,
    event_id: int,
    resolution: str = Form(...),
    notes: str = Form(...),
):
    require_csrf_or_same_origin(request)
    user = require_any_role(request, ("admin",))
    chosen = resolution.strip().lower()
    clean_notes = notes.strip()
    if chosen not in _RESOLUTIONS or not clean_notes or len(clean_notes) > 1000:
        raise HTTPException(422, "Esito o nota non validi")

    with pg() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                """
                UPDATE paypal_webhook_events
                SET reviewed_at=now(), reviewed_by_user_id=%s,
                    review_resolution=%s, review_notes=%s
                WHERE id=%s
                  AND verification_status IN ('manual_review','failed')
                  AND reviewed_at IS NULL
                RETURNING event_id, event_type, order_id
                """,
                (int(user["id"]), chosen, clean_notes, int(event_id)),
            )
            reviewed = cur.fetchone()
            if not reviewed:
                raise HTTPException(404, "Evento non trovato o già gestito")
            cur.execute(
                """
                INSERT INTO audit_log (
                    user_id, role, action, entity_type, entity_id,
                    ip, user_agent, meta, created_at
                ) VALUES (
                    %s, 'admin', 'paypal_webhook_reviewed', 'orders', %s,
                    NULL, 'admin-paypal-webhooks',
                    jsonb_build_object(
                        'event_id', %s::text,
                        'event_type', %s::text,
                        'resolution', %s::text
                    ), now()
                )
                """,
                (
                    int(user["id"]),
                    reviewed.get("order_id"),
                    reviewed["event_id"],
                    reviewed["event_type"],
                    chosen,
                ),
            )
            conn.commit()
    return RedirectResponse("/admin/paypal-webhooks?view=open", status_code=303)
