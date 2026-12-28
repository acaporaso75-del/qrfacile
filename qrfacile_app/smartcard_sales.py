"""SmartCard is an explicit purchase after trial. Public cards remain independent."""

import os
import secrets
from datetime import datetime, timezone

from fastapi import HTTPException
from .module_plans import Plan, month, preview

PLANS = {
    "social1": Plan("SmartCard Individuale", 990, 12, 0, "anno", team=1),
    "social5": Plan("SmartCard Team 5", 3990, 12, 0, "anno", team=5),
    "social10": Plan("SmartCard Team 10", 6990, 12, 0, "anno", team=10),
}


def enabled(mode):
    if (
        os.getenv("QRFACILE_SMARTCARD_TRIAL") != "1"
        or os.getenv("QRFACILE_SMARTCARD_SALES") != "1"
        or mode != os.getenv("PAYPAL_MODE")
    ):
        return False
    if mode == "live":
        return os.getenv("APP_ENV") == "production" and os.getenv("APP_BASE_URL") in (
            "https://qrfacile.it",
            "https://www.qrfacile.it",
        )
    return mode == "sandbox" and preview()


def lock(cur, uid, mode):
    cur.execute("SELECT pg_advisory_xact_lock(hashtext('smartcard-sales'),%s)", (uid,))
    cur.execute("SELECT current_database() AS name")
    expected = {"live": "qrfacile_db", "sandbox": "qrfacile_staging_db"}.get(mode)
    if not expected or cur.fetchone()["name"] != expected:
        raise HTTPException(503, "Ambiente SmartCard non valido")


def current(cur, uid, mode):
    cur.execute(
        """SELECT seats, ends_at, order_id FROM smartcard_sales
        WHERE owner_id=%s AND environment=%s AND starts_at<=now() AND ends_at>now()
        ORDER BY ends_at DESC LIMIT 1""",
        (uid, mode),
    )
    return cur.fetchone()


def cards(cur, uid):
    cur.execute(
        """SELECT COUNT(*) AS n FROM business_cards WHERE owner_user_id=%s
        AND published IS NOT NULL AND suspended_at IS NULL""",
        (uid,),
    )
    return cur.fetchone()["n"]


def check_start(cur, uid, sku, mode, order_id=0):
    if not enabled(mode):
        raise HTTPException(403)
    lock(cur, uid, mode)
    cur.execute(
        "SELECT owner_id FROM smartcard_trials WHERE owner_id=%s AND expires_at<=now()",
        (uid,),
    )
    if not cur.fetchone():
        raise HTTPException(403, "Prima utilizza i 90 giorni gratuiti.")
    if current(cur, uid, mode):
        raise HTTPException(409, "SmartCard è già attiva.")
    if cards(cur, uid) > PLANS[sku].team:
        raise HTTPException(409, "Scegli un piano per tutti i biglietti pubblicati.")
    cur.execute(
        """SELECT id FROM orders WHERE user_id=%s AND payment_environment=%s
        AND id<>%s AND pack=ANY(%s) AND status='pending'
        AND (paypal_capture_requested_at IS NOT NULL OR created_at>extract(epoch FROM now())-21600)
        LIMIT 1""",
        (uid, mode, order_id, ["pass_" + k for k in PLANS]),
    )
    if cur.fetchone():
        raise HTTPException(
            409,
            "Hai già un pagamento SmartCard in corso. Controlla gli ordini prima di riprovare.",
        )


def grant(cur, order, sku, paid):
    uid, mode = order["user_id"], order["payment_environment"]
    lock(cur, uid, mode)
    start = datetime.fromtimestamp(paid, tz=timezone.utc)
    cur.execute(
        "SELECT owner_id FROM smartcard_trials WHERE owner_id=%s AND expires_at<=%s",
        (uid, start),
    )
    if not cur.fetchone() or current(cur, uid, mode):
        raise HTTPException(409, "Verificare il pagamento SmartCard.")
    cur.execute(
        """INSERT INTO smartcard_sales
        (order_id,owner_id,environment,seats,starts_at,ends_at) VALUES (%s,%s,%s,%s,%s,%s)""",
        (order["id"], uid, mode, PLANS[sku].team, start, month(start, 12)),
    )


def access(uid):
    from .business_card_ui import db

    mode = os.getenv("PAYPAL_MODE")
    with db() as conn, conn.cursor() as cur:
        row = current(cur, uid, mode)
        return row, cards(cur, uid)


def panel(request, uid):
    from .business_card_ui import form_token
    from .checkout_ui import paypal_checkout_script
    from .module_plans import ROME

    row, count = access(uid)
    if row:
        end = row["ends_at"].astimezone(ROME).strftime("%d/%m/%Y alle %H:%M")
        warning = (
            "Superato il limite. Sospendi i biglietti in eccesso per scaricare il kit."
            if count > row["seats"]
            else ""
        )
        return f"<p>Ordine {int(row['order_id'])} · {count}/{row['seats']} biglietti. Scadenza {end} (ora italiana). {warning}</p>"
    title = "PayPal Sandbox" if os.getenv("PAYPAL_MODE") == "sandbox" else "PayPal"
    html = f"""<p>Hai {count} biglietti pubblicati. Scegli 12 mesi senza rinnovo automatico.
        Nessun addebito finché non confermi su {title}.</p>
        <a href="/app/billing-profile?next=%2Fapp%2Fbusiness-cards">Controlla i dati di fatturazione</a>"""
    for sku, plan in PLANS.items():
        if plan.team >= count:
            price = f"{plan.cents / 100:.2f}".replace(".", ",")
            html += f"""<form method="post" action="/paypal/start" data-paypal-checkout>{form_token(request)}
                <input type="hidden" name="pack" value="pass_{sku}">
                <input type="hidden" name="request_key" value="{secrets.token_hex(16)}">
                <label><input required type="checkbox" name="fiscal_confirmation" value="IT_ORDINARY">
                Confermo di acquistare per un’impresa italiana in regime ordinario.</label>
                <button data-paypal-submit>{plan.name} · Paga {price} € IVA inclusa con {title}</button>
                <p data-paypal-status role="status" aria-live="polite" hidden></p></form>"""
    if "<form" in html:
        html += paypal_checkout_script()
    if count > 10:
        html += '<a href="/support">Contattaci per più di 10 biglietti</a>'
    return html
