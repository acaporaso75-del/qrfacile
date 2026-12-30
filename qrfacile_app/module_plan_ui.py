"""One-off purchases and free trial."""

import os
from .pass_checkout import checkout_enabled
from .module_plans import preview

import secrets
from html import escape

from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from psycopg.rows import dict_row

from .auth_core import require_any_role
from .checkout_ui import NOT_NOW, live_refusal, logger, paypal_checkout_script
from .csrf_core import csrf_input, require_csrf
from .db import pg
from .module_plans import BUNDLES, CATALOG, ROME, TRIAL, enabled, grant
from .services.billing_profile import billing_profile_from_winery, load_billing_profile, normalize_billing_profile

router = APIRouter()
ROOT = "/app/piani"
PRIVATE = {"Cache-Control": "private, no-store", "X-Robots-Tag": "noindex"}


def owner(request):
    if not enabled():
        raise HTTPException(404)
    return int(
        require_any_role(request, ("admin", "winery", "business", "studio"))["id"]
    )


def price(cents):
    return f"{cents // 100},{cents % 100:02d} €"


def box(request, sku):
    plan = CATALOG[sku]
    extra = (
        f"<p>{plan.qr} QR · {plan.ai} grafiche AI · {plan.team} collaboratori. Modifiche ordinarie incluse.</p>"
        if sku in BUNDLES
        else ""
    )
    return f'<article><h3>{plan.name}</h3><b>{price(plan.cents)}</b> / {plan.unit}{extra}<p><a href="{ROOT}?sku={sku}#riepilogo">Vedi dettagli →</a></p></article>'


def action(request, sku, text, module=""):
    back = f'<input type="hidden" name="ai_module" value="{escape(module)}">' if module else ""
    return f'<form method="post" action="{ROOT}">{csrf_input(request)}<input type="hidden" name="sku" value="{sku}"><input type="hidden" name="token" value="{secrets.token_hex(16)}">{back}<button>{text}</button></form>'


def refusal(conn, uid, sku, role=""):
    """Why /paypal/start would refuse this plan, empty when it would not. Missing invoice data are asked there."""
    pack = f"pass_{sku}"
    with conn.cursor(row_factory=dict_row) as cur:
        if os.getenv("PAYPAL_MODE") == "live":
            reason = live_refusal(cur, pack, uid, role)
            if reason:
                return reason
        profile = load_billing_profile(cur, uid)
        if not profile:
            # Same source as the checkout: a winery may have only its own fiscal data.
            cur.execute(
                """SELECT to_jsonb(w) AS profile FROM wineries w JOIN users u ON u.id=w.owner_user_id
                   WHERE w.owner_user_id=%s AND u.role='winery' LIMIT 1""",
                (uid,),
            )
            profile = billing_profile_from_winery((cur.fetchone() or {}).get("profile") or {})
    try:
        customer = normalize_billing_profile(profile or {})
    except HTTPException:
        return ""
    if customer["country"] == "IT" and customer["customer_type"] == "company":
        return ""
    return (
        "I piani si acquistano online solo da imprese con sede in Italia. "
        f'<a href="{billing_link(sku)}">Controlla i dati di fatturazione</a> o <a href="/support?subject={pack}">scrivi all’assistenza</a>.'
    )


def billing_link(sku):
    return f"/app/billing-profile?next=%2Fapp%2Fpiani%3Fsku%3D{sku}"


@router.get(ROOT)
def catalog(request: Request, sku: str = "", ordine: int = 0, msg: str = "", err: str = ""):
    uid = owner(request)
    with pg() as conn:
        rows = conn.execute(
            """SELECT p.*,now() AS ts,
        (SELECT COUNT(*) FROM module_allocations WHERE pass_id=p.id AND kind<>'ai') AS qr
        FROM module_passes p WHERE owner_id=%s ORDER BY id DESC""",
            (uid,),
        ).fetchall()
    plan = CATALOG[TRIAL]
    trial = next((r for r in rows if r["sku"] == "trial"), None)
    if trial:
        end = trial["ends_at"].astimezone(ROME).strftime("%d/%m/%Y alle %H:%M")
        cta = (
            (
                "Prova attiva fino al "
                if trial["ts"] < trial["ends_at"]
                else "Prova terminata il "
            )
            + end
            + f" · ora italiana · {trial['qr']}/{plan.qr} QR"
        )
    else:
        cta = action(request, "trial", "Avvia 90 giorni gratis")
    sandbox = preview()
    details = ""
    if sku:
        if sku not in CATALOG:
            raise HTTPException(404)
        item = CATALOG[sku]
        choice = NOT_NOW
        selling = checkout_enabled(os.getenv("PAYPAL_MODE"))
        if selling:
            role = (getattr(request.state, "_auth_user", None) or {}).get("role", "")
            try:
                with pg() as conn:
                    refused = refusal(conn, uid, sku, role)
            except Exception as exc:  # the plans stay readable; only the kind of error is logged, never its data
                logger.error("Controllo dell'acquisto di un piano non riuscito: %s", type(exc).__name__)
                refused = NOT_NOW
        if selling and refused:
            choice = f"<p>{refused}</p>"
        elif selling:
            choice = f"""<form method="post" action="/paypal/start" data-paypal-checkout>{csrf_input(request)}
            <input type="hidden" name="pack" value="pass_{sku}">
            <input type="hidden" name="request_key" value="{secrets.token_hex(16)}">
            <p><a href="{billing_link(sku)}">Controlla i dati di fatturazione</a></p>
            <label><input required type="checkbox" name="fiscal_confirmation" value="IT_ORDINARY">
            Confermo di acquistare per un’impresa italiana in regime ordinario.</label>
            <p><button data-paypal-submit>Paga {price(item.cents)} con PayPal {"Sandbox" if sandbox else ""}</button></p>
            <p data-paypal-status role="status" aria-live="polite" hidden></p></form>{paypal_checkout_script()}"""
        elif sandbox:
            choice = action(request, sku, "Conferma simulazione · 0 €")
        details = f'<section id="riepilogo"><h2>{item.name} · {price(item.cents)}</h2><p>Prezzo per {item.unit}. Pagamento singolo, nessun rinnovo automatico.</p>{choice}</section>'
    notice = f'<section role="status" class="notice">{escape(msg)}</section>' if msg else ""
    notice += f'<section role="alert" class="notice">{escape(err)}</section>' if err else ""
    receipt = ""
    history = ""
    for r in rows:
        if r["sku"] == "trial":
            continue
        end = r["ends_at"]
        until = end.astimezone(ROME).strftime("%d/%m/%Y %H:%M") if end else "una tantum"
        if (
            ordine > 0
            and r["request_key"] == f"order:{ordine}"
            and r["source"] == ("paypal_sandbox" if sandbox else "paypal_live")
        ):
            receipt = f'<section id="ricevuta" role="status"><h2>{"Prova Sandbox completata" if sandbox else "Pagamento completato"}</h2><p>{escape(CATALOG[r["sku"]].name)} · {price(r["amount_cents"])} · {until}. Nessun rinnovo automatico.</p><a href="/app/start">Vai ai moduli</a></section>'
        history += f"<p>{escape(CATALOG[r['sku']].name)} · {price(r['amount_cents'])} · {until}</p>"
    return HTMLResponse(
        f"""<!doctype html><html lang="it"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>QRFacile · Piani e prezzi</title>
<style>*{{box-sizing:border-box}}body{{margin:0;background:#f4f6f3;color:#12383a;font:16px/1.5 system-ui}}main{{max-width:980px;margin:auto;padding:20px}}section,article{{background:white;padding:22px;border-radius:20px;margin-top:12px}}section.trial{{background:#103c3b;color:white}}button{{font:inherit;font-weight:700;background:#ffdc76;color:#16322d;border:0;border-radius:30px;padding:13px 20px;cursor:pointer}}a{{color:#055b51;font-weight:700}}.notice{{border:2px solid #055b51;font-weight:700}}.grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(255px,100%),1fr));gap:12px}}b{{font-size:24px}}h1,h2,h3{{line-height:1.15}}h3{{margin-top:0}}article p:last-child{{margin-bottom:0}}</style>
<main><a href="/app/start">← Centro Moduli</a><p>{"STAGING PRIVATO · NESSUN ADDEBITO" if sandbox else "PIANI E PREZZI"}</p>
{notice}{receipt}<section class="trial"><h1>90 giorni per provare QRFacile</h1><p>Una sola prova per account, dal clic di attivazione. {plan.qr} QR, {plan.team} collaboratori e {plan.ai} grafiche AI al mese. Nessuna carta, nessun rinnovo automatico.</p><strong>{cta}</strong></section>
<p>Alla scadenza scegli se continuare. I QR esistenti conservano la durata prevista. Wine mantiene i propri crediti da 10 e 25 anni. Le tre anteprime AI sono gratuite. La grafica si conteggia alla conferma.</p>
{details}<h2>Piani mensili</h2><div class="grid">{"".join(box(request, k) for k in BUNDLES)}</div>
<h2>Singoli servizi</h2><div class="grid">{"".join(box(request, k) for k in CATALOG if k not in BUNDLES)}</div>
<p>Prezzi in euro, IVA inclusa. Il rinnovo richiede una nuova scelta.</p>
<h2>{"Simulazioni di acquisto" if sandbox else "I tuoi acquisti"}</h2>{history or "Nessun acquisto."}</main></html>""",
        headers=PRIVATE,
    )


@router.post(ROOT)
def activate(
    request: Request,
    sku: str = Form(...),
    token: str = Form(...),
    csrf_token: str = Form(...),
    ai_module: str = Form(""),
):
    uid = owner(request)
    require_csrf(request, csrf_token)
    if len(token) != 32 or not token.isalnum():
        raise HTTPException(422)
    with pg() as conn:
        grant(conn, uid, sku, token)
    from .ai_design import SAMPLES, enabled as ai_enabled
    if sku == "trial" and ai_module in SAMPLES and ai_enabled():
        return RedirectResponse(f"/app/ai/{ai_module}/prova#grafica", 303, headers=PRIVATE)
    return RedirectResponse(ROOT, 303, headers=PRIVATE)
