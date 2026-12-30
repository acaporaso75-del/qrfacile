# /opt/qrfacile/qrfacile_app/paypal_ui.py

import asyncio
import logging
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
import hashlib
import hmac
import json
import os
import re
import time
import requests
from decimal import Decimal, InvalidOperation
from urllib.parse import quote_plus, urlencode, urlsplit

from fastapi import APIRouter, Request, HTTPException, Form
from fastapi.responses import RedirectResponse, HTMLResponse, JSONResponse
from psycopg.rows import dict_row
from starlette.background import BackgroundTask

from qrfacile_app.auth_core import require_any_role
from qrfacile_app.checkout_ui import business_refused
from qrfacile_app.csrf_core import csrf_token_for_request, require_csrf
from qrfacile_app.db import pg
from qrfacile_app.annual_packages import fulfill_legacy_plan, wine_quote, grant_annual_units, load_order_product, validate_capture
from qrfacile_app.fiscal_profile import normalized_italian_fiscal_profile
from qrfacile_app.modules.switches import is_enabled
from qrfacile_app.services.billing_profile import (
    billing_profile_from_winery,
    load_billing_profile,
    normalize_billing_profile,
)
from qrfacile_app.services.vat import link_quote
from qrfacile_app.legal_core import LINK_LEGAL_DOCUMENTS, has_link_acceptance
from qrfacile_app.pricing_config import LINK_PACK_KEY
from qrfacile_app import pass_checkout, smartcard_sales
from qrfacile_app.services.invoice_handoff import handoff_after_payment

from qrfacile_app.pricing_config import (
    get_purchase_pack,
)

router = APIRouter()
logger = logging.getLogger("qrfacile.paypal")


PAYPAL_CLIENT_ID = (os.getenv("PAYPAL_CLIENT_ID") or "").strip()
PAYPAL_SECRET = (os.getenv("PAYPAL_SECRET") or "").strip()
PAYPAL_WEBHOOK_ID = (os.getenv("PAYPAL_WEBHOOK_ID") or "").strip()
PAYPAL_MODE = (os.getenv("PAYPAL_MODE") or "sandbox").strip().lower()

if PAYPAL_MODE not in {"sandbox", "live"}:
    raise RuntimeError("PAYPAL_MODE deve essere sandbox oppure live")

if PAYPAL_MODE == "live":
    PAYPAL_BASE = "https://api-m.paypal.com"
else:
    PAYPAL_BASE = "https://api-m.sandbox.paypal.com"


def now() -> int:
    return int(time.time())


def _base_url(request: Request) -> str:
    base = getattr(request.app.state, "app_base_url", "").rstrip("/")

    if base:
        return base

    host = request.headers.get("host", "localhost:8000")
    return f"{request.url.scheme}://{host}"


_sleep = time.sleep
_RETRY_DELAYS = (0.5, 1.5)
_NOT_SENT_MARKERS = ("Failed to resolve", "NameResolutionError", "NewConnectionError",
                     "Name or service not known", "Temporary failure in name resolution")


def _request_not_sent(exc: requests.RequestException) -> bool:
    """True only when the request never reached PayPal (DNS or connect failure)."""
    if isinstance(exc, requests.exceptions.ConnectTimeout):
        return True
    if not isinstance(exc, requests.exceptions.ConnectionError):
        return False
    reason = getattr(exc.args[0], "reason", None) if exc.args else None
    try:
        from urllib3.exceptions import NewConnectionError

        if isinstance(reason, NewConnectionError):
            return True
    except ImportError:  # pragma: no cover - urllib3 always ships with requests
        pass
    text = f"{exc} {reason}"
    return any(marker in text for marker in _NOT_SENT_MARKERS)


def _paypal_post(url: str, **kwargs):
    """requests.post with up to 3 attempts when the server could not reach PayPal at all.

    Intermittent DNS on the host must not cancel a checkout. A request that
    may have reached PayPal is never repeated here (create and capture carry a
    PayPal-Request-Id anyway, so PayPal would not duplicate them).
    """
    for attempt in range(len(_RETRY_DELAYS) + 1):
        try:
            return requests.post(url, **kwargs)
        except requests.RequestException as exc:
            if attempt == len(_RETRY_DELAYS) or not _request_not_sent(exc):
                raise
            logger.warning("PayPal non raggiungibile (tentativo %s), nuovo tentativo", attempt + 1)
            _sleep(_RETRY_DELAYS[attempt])
    raise RuntimeError("unreachable")  # pragma: no cover


_monotonic = time.monotonic
_TOKEN_MARGIN_SECONDS = 120  # longer than one call with its connection retries
_token_cache: tuple[tuple[str, str], str, float] | None = None


def _remember_token(token: str, expires_in: object) -> None:
    """Keep the token only when PayPal declared a usable expiry."""
    global _token_cache
    if isinstance(expires_in, bool) or not isinstance(expires_in, (int, float)):
        return
    if expires_in > _TOKEN_MARGIN_SECONDS:
        _token_cache = (
            (PAYPAL_BASE, PAYPAL_CLIENT_ID), token, _monotonic() + expires_in - _TOKEN_MARGIN_SECONDS,
        )


class _TokenNotRenewed(RuntimeError):
    """PayPal refused the request (401) and no new token could be obtained."""


def _with_token(send, token: str | None = None):
    """Send a PayPal request; renew the token once if PayPal no longer accepts it.

    A 401 means that the request was not processed, so sending the same request
    again (same PayPal-Request-Id) is safe.
    """
    global _token_cache
    token = token or _paypal_token()
    response = send(token)
    if response.status_code != 401:
        return response
    cached = _token_cache
    if cached and cached[1] == token:
        _token_cache = None
    try:
        token = _paypal_token()
    except (HTTPException, RuntimeError) as exc:
        raise _TokenNotRenewed("Autenticazione PayPal non rinnovata") from exc
    return send(token)


def _paypal_token() -> str:
    cached = _token_cache
    if cached and cached[0] == (PAYPAL_BASE, PAYPAL_CLIENT_ID) and _monotonic() < cached[2]:
        return cached[1]

    if not PAYPAL_CLIENT_ID or not PAYPAL_SECRET:
        raise HTTPException(
            500,
            "PayPal non configurato: mancano PAYPAL_CLIENT_ID / PAYPAL_SECRET",
        )

    try:
        r = _paypal_post(
            f"{PAYPAL_BASE}/v1/oauth2/token",
            auth=(PAYPAL_CLIENT_ID, PAYPAL_SECRET),
            data={"grant_type": "client_credentials"},
            timeout=30,
        )
    except requests.RequestException as exc:
        raise RuntimeError("Connessione PayPal non disponibile") from exc

    if r.status_code >= 400:
        raise HTTPException(
            500,
            "Autenticazione PayPal temporaneamente non disponibile",
        )

    try:
        data = r.json()
    except ValueError as exc:
        raise RuntimeError("Risposta PayPal non valida") from exc
    token = data.get("access_token")

    if not token:
        raise HTTPException(
            500,
            "PayPal non ha restituito access_token",
        )

    _remember_token(token, data.get("expires_in"))
    return token


def _approve_url(value: object) -> str:
    url = str(value or "").strip()
    parsed = urlsplit(url)
    expected_host = "www.paypal.com" if PAYPAL_MODE == "live" else "www.sandbox.paypal.com"
    if parsed.scheme != "https" or parsed.hostname != expected_host:
        raise RuntimeError("Link di approvazione PayPal non valido")
    return url


# Documented answers to a capture that mean no money was taken. Anything else, such as
# ORDER_ALREADY_CAPTURED or an unknown code, stays reserved until it is reconciled.
CAPTURE_REFUSED_ISSUES = frozenset({
    "COMPLIANCE_VIOLATION", "INSTRUMENT_DECLINED", "MAX_NUMBER_OF_PAYMENT_ATTEMPTS_EXCEEDED", "ORDER_NOT_APPROVED",
    "PAYEE_BLOCKED_TRANSACTION", "PAYER_ACCOUNT_LOCKED_OR_CLOSED", "PAYER_ACCOUNT_RESTRICTED", "PAYER_ACTION_REQUIRED",
    "PAYER_CANNOT_PAY", "PAYMENT_DENIED", "REDIRECT_PAYER_FOR_ALTERNATE_FUNDING", "TRANSACTION_BLOCKED_BY_PAYEE",
    "TRANSACTION_LIMIT_EXCEEDED", "TRANSACTION_RECEIVING_LIMIT_EXCEEDED", "TRANSACTION_REFUSED",
})


def _capture_refused(response) -> bool:
    """True only when PayPal states that this payment was not taken."""
    try:
        body = response.json()
        if response.status_code == 422:
            issues = [detail["issue"] for detail in body["details"]]
            return bool(issues) and all(issue in CAPTURE_REFUSED_ISSUES for issue in issues)
        if response.status_code in (200, 201):
            states = [capture["status"] for unit in body["purchase_units"] for capture in unit["payments"]["captures"]]
            return bool(states) and all(state in ("DECLINED", "FAILED") for state in states)
    except (KeyError, TypeError, ValueError):
        pass
    return False


def _close_refused_order(order_id: int, pack: str | None = None) -> RedirectResponse:
    """Nothing captures a cancelled order, so the customer can safely start a new purchase."""
    logger.warning("Pagamento PayPal rifiutato per ordine %s", order_id)
    try:
        with pg() as conn:
            with conn.cursor() as cur:
                cur.execute("""UPDATE orders SET status='cancelled'
                               WHERE id=%s AND status='pending' AND paid_at IS NULL""", (order_id,))
            conn.commit()
    except Exception:
        logger.exception("Impossibile chiudere l'ordine PayPal rifiutato %s", order_id)
        return _refused_reply(pack, "Se non riesci a ripetere l'acquisto, contatta l'assistenza.")
    return _refused_reply(pack)


def _refused_reply(pack: str | None, advice: str = "Puoi riprovare con un altro metodo di pagamento.") -> RedirectResponse:
    message = f"Pagamento rifiutato da PayPal: non ti è stato addebitato nulla. {advice}"
    return RedirectResponse(_shop_url(pack, err=message), status_code=303)


def _cancel_failed_order(order_id: int) -> None:
    try:
        with pg() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "UPDATE orders SET status='cancelled' WHERE id=%s AND status='pending' AND paypal_capture_requested_at IS NULL",
                    (int(order_id),),
                )
                conn.commit()
    except Exception:
        logger.exception("Impossibile annullare l'ordine PayPal fallito %s", order_id)


def _is_smartcard(pack: str | None) -> bool:
    return pass_checkout.sku_for(pack) in smartcard_sales.PLANS


def _shop_url(pack: str | None, **message: str) -> str:
    """Page where the purchase started, with an optional message."""
    sku = pass_checkout.sku_for(pack)
    path, query = "/app/billing", message
    if sku in smartcard_sales.PLANS:
        path = "/app/business-cards" if message else "/app/business-cards#smartcard"
    elif sku:
        path, query = "/app/piani", {"sku": sku, **message}
    return f"{path}?{urlencode(query)}" if query else path


def _checkout_error(order_id: int, exc: Exception, pack: str | None = None) -> RedirectResponse:
    logger.warning("Checkout PayPal fallito per ordine %s: %s", order_id, type(exc).__name__)
    _cancel_failed_order(order_id)
    message = "PayPal non è temporaneamente raggiungibile. Riprova tra qualche minuto."
    if _is_smartcard(pack):
        return RedirectResponse(_shop_url(pack, err=message), status_code=303)
    return RedirectResponse(
        f"/app/billing?err={quote_plus(message)}",
        status_code=303,
    )


def _capture_error(order_id: int, exc: Exception, pack: str | None = None, *, requested: bool = True) -> RedirectResponse:
    """``requested`` is False only when PayPal was certainly never asked to take the money."""
    logger.warning("Conferma PayPal fallita per ordine %s: %s", order_id, type(exc).__name__)
    message = (
        "Stiamo verificando il pagamento. Non pagare di nuovo: controlla questa pagina "
        "tra qualche minuto o scrivi all'assistenza."
    )
    if _is_smartcard(pack):
        if not requested:
            message = "PayPal non è temporaneamente raggiungibile. Non ti è stato addebitato nulla: riprova tra qualche minuto."
        return RedirectResponse(_shop_url(pack, err=message), status_code=303)
    return RedirectResponse(
        f"/app/billing?err={quote_plus(message)}",
        status_code=303,
    )


def _billing_winery_id(cur, user: dict) -> int | None:
    role = (user.get("role") or "").lower().strip()
    uid = int(user["id"])

    if role == "winery":
        cur.execute(
            """
            SELECT id
            FROM wineries
            WHERE owner_user_id=%s
            LIMIT 1
            """,
            (uid,),
        )

        r = cur.fetchone()

        return int(r["id"]) if r and r.get("id") else None

    if role == "admin":
        cur.execute(
            """
            SELECT admin_active_winery_id
            FROM users
            WHERE id=%s
            LIMIT 1
            """,
            (uid,),
        )

        r = cur.fetchone() or {}

        return (
            int(r["admin_active_winery_id"])
            if r.get("admin_active_winery_id")
            else None
        )

    return None


def _add_credit(
    cur,
    user_id: int,
    credit_type: str,
    delta: int,
    reason: str,
    ref_table: str,
    ref_id: int,
):
    if not delta:
        return

    cur.execute(
        """
        INSERT INTO credit_ledger (
          user_id,
          credit_type,
          delta,
          reason,
          ref_table,
          ref_id,
          created_at
        )
        VALUES (%s,%s,%s,%s,%s,%s,%s)
        """,
        (
            int(user_id),
            credit_type,
            int(delta),
            reason,
            ref_table,
            int(ref_id),
            now(),
        ),
    )


def _fulfill_completed_order(cur, order: dict, capture_id: str, paid_timestamp: int) -> bool:
    """Mark and grant a locked order exactly once.

    The caller must select the order FOR UPDATE in the current transaction.
    """
    status = str(order.get("status") or "").strip().lower()
    stored_capture_id = str(order.get("paypal_capture_id") or "").strip()
    if status == "paid":
        if stored_capture_id and stored_capture_id != capture_id:
            raise RuntimeError("Ordine già pagato con capture PayPal differente")
        return False
    if status != "pending":
        raise RuntimeError("Stato ordine non pagabile")

    data = load_order_product(order)
    order_id = int(order["id"])
    user_id = int(order["user_id"])
    cur.execute(
        """
        UPDATE orders
        SET status='paid', paypal_capture_id=%s, paid_at=%s
        WHERE id=%s AND status='pending'
        """,
        (capture_id, paid_timestamp, order_id),
    )
    if getattr(cur, "rowcount", 1) != 1:
        raise RuntimeError("Ordine PayPal non aggiornato in modo atomico")

    if data.get("kind")=="module_pass" or pass_checkout.sku_for(order.get("pack")):
        pass_checkout.fulfill(cur,order,data,paid_timestamp)
        return True
    if data.get("annual"):
        grant_annual_units(
            cur,
            user_id=user_id,
            order_id=order_id,
            units=int(data["wine_credits"]),
            paid_at=paid_timestamp,
        )
    elif int(data.get("wine_credits") or 0):
        _add_credit(
            cur,
            user_id,
            "wine",
            int(data["wine_credits"]),
            "purchase",
            "orders",
            order_id,
        )

    if int(data.get("generic_credits") or 0):
        _add_credit(
            cur,
            user_id,
            "generic",
            int(data["generic_credits"]),
            "purchase",
            "orders",
            order_id,
        )
    if data.get("legacy_plan_days"):
        fulfill_legacy_plan(cur, order, paid_timestamp, data["legacy_plan_days"])
    return True


def _webhook_capture_identity(event: dict, order: dict) -> tuple[str, str]:
    try:
        resource = event["resource"]
        capture_id = str(resource["id"]).strip()
        paypal_order_id = str(
            resource["supplementary_data"]["related_ids"]["order_id"]
        ).strip()
        amount = resource["amount"]
        expected = Decimal(int(order["amount_cents"])) / 100
        actual = Decimal(str(amount["value"]))
        if (
            event.get("event_type") != "PAYMENT.CAPTURE.COMPLETED"
            or str(resource.get("status") or "").upper() != "COMPLETED"
            or not capture_id
            or paypal_order_id != str(order.get("paypal_order_id") or "").strip()
            or str(amount.get("currency_code") or "") != str(order.get("currency") or "")
            or actual != expected
        ):
            raise ValueError("capture mismatch")
        return paypal_order_id, capture_id
    except (KeyError, TypeError, ValueError, InvalidOperation, ArithmeticError) as exc:
        raise RuntimeError("Evento capture PayPal non coerente con ordine") from exc


_PAYPAL_WEBHOOK_CERT_HOSTS = {
    "sandbox": frozenset({"api-m.sandbox.paypal.com", "api.sandbox.paypal.com"}),
    "live": frozenset({"api-m.paypal.com"}),
}
_PAYPAL_WEBHOOK_CERT_PATH = re.compile(r"/v1/notifications/certs/[A-Za-z0-9_-]+")


def _cert_url_allowed(value: str, mode: str) -> bool:
    if "?" in value or "#" in value or any(c.isspace() or ord(c) < 32 for c in value):
        return False
    try:
        cert = urlsplit(value)
    except ValueError:
        return False
    return (
        cert.scheme == "https"
        and any(
            cert.netloc.lower() in (host, f"{host}:443")
            for host in _PAYPAL_WEBHOOK_CERT_HOSTS.get(mode, ())
        )
        and _PAYPAL_WEBHOOK_CERT_PATH.fullmatch(cert.path) is not None
    )


def _verify_paypal_webhook(event: dict, headers) -> bool:
    if not PAYPAL_WEBHOOK_ID:
        raise HTTPException(503, "Webhook PayPal non configurato")

    names = {
        "transmission_id": "paypal-transmission-id",
        "transmission_time": "paypal-transmission-time",
        "cert_url": "paypal-cert-url",
        "auth_algo": "paypal-auth-algo",
        "transmission_sig": "paypal-transmission-sig",
    }
    values = {key: str(headers.get(name) or "").strip() for key, name in names.items()}
    if any(not value for value in values.values()):
        logger.warning("paypal_webhook_signature_rejected: missing_headers")
        return False

    if not _cert_url_allowed(values["cert_url"], PAYPAL_MODE):
        logger.warning("paypal_webhook_signature_rejected: cert_host_not_allowed")
        return False

    token = _paypal_token()

    def send(access_token):
        return _paypal_post(
            f"{PAYPAL_BASE}/v1/notifications/verify-webhook-signature",
            headers={
                "Authorization": f"Bearer {access_token}",
                "Content-Type": "application/json",
            },
            json={
                **values,
                "webhook_id": PAYPAL_WEBHOOK_ID,
                "webhook_event": event,
            },
            timeout=30,
        )

    try:
        response = _with_token(send, token)
    except requests.RequestException as exc:
        raise HTTPException(503, "Verifica webhook PayPal non disponibile") from exc
    if response.status_code >= 400:
        raise HTTPException(503, "Verifica webhook PayPal non disponibile")
    try:
        result = response.json()
    except ValueError as exc:
        raise HTTPException(503, "Risposta verifica webhook non valida") from exc
    if not isinstance(result, dict) or str(result.get("verification_status") or "").upper() != "SUCCESS":
        logger.warning("paypal_webhook_signature_rejected: verification_failed")
        return False
    return True


_PAYPAL_MANUAL_REVIEW_EVENTS = {
    "PAYMENT.CAPTURE.DENIED",
    "PAYMENT.CAPTURE.REFUNDED",
    "PAYMENT.CAPTURE.REVERSED",
    "CHECKOUT.PAYMENT-APPROVAL.REVERSED",
    "CUSTOMER.DISPUTE.CREATED",
}


_WEBHOOK_MAX_BYTES = 262_144
# Notifications wait for PayPal and the database here, never on the event loop
# nor in the threads shared by the ordinary pages.
_webhook_workers = ThreadPoolExecutor(max_workers=4, thread_name_prefix="paypal-webhook")


async def _read_webhook_body(request: Request) -> bytes:
    """Read the body, stopping as soon as it exceeds the limit."""
    declared = request.headers.get("content-length", "")
    if declared.isdecimal() and int(declared[:20]) > _WEBHOOK_MAX_BYTES:
        raise HTTPException(413, "Payload webhook non valido")
    raw = bytearray()
    async for chunk in request.stream():
        if len(raw) + len(chunk) > _WEBHOOK_MAX_BYTES:
            raise HTTPException(413, "Payload webhook non valido")
        raw += chunk
    if not raw:
        raise HTTPException(413, "Payload webhook non valido")
    return bytes(raw)


@router.post("/paypal/webhook")
async def paypal_webhook(request: Request):
    raw = await _read_webhook_body(request)
    try:
        event = json.loads(raw)
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise HTTPException(400, "Payload webhook non valido") from exc
    if not isinstance(event, dict):
        raise HTTPException(400, "Payload webhook non valido")

    event_id = str(event.get("id") or "").strip()
    event_type = str(event.get("event_type") or "").strip().upper()
    if not event_id or len(event_id) > 128 or not event_type or len(event_type) > 128:
        raise HTTPException(400, "Identità webhook non valida")
    return await asyncio.get_running_loop().run_in_executor(
        _webhook_workers, _process_webhook, raw, event, event_id, event_type, request.headers,
    )


def _process_webhook(raw: bytes, event: dict, event_id: str, event_type: str, headers) -> JSONResponse:
    if not _verify_paypal_webhook(event, headers):
        raise HTTPException(400, "Firma webhook PayPal non valida")

    payload_sha256 = hashlib.sha256(raw).hexdigest()
    resource = event.get("resource") if isinstance(event.get("resource"), dict) else {}
    resource_id = str(resource.get("id") or "").strip() or None
    related = resource.get("supplementary_data") or {}
    related_ids = related.get("related_ids") if isinstance(related, dict) else {}
    paypal_order_id = (
        str((related_ids or {}).get("order_id") or "").strip() or None
        if isinstance(related_ids, dict)
        else None
    )

    with pg() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                """
                INSERT INTO paypal_webhook_events (
                    event_id, event_type, payment_environment, verification_status,
                    resource_id, paypal_order_id, payload_sha256, verified_at
                ) VALUES (%s,%s,%s,'verified',%s,%s,%s,now())
                ON CONFLICT (event_id) DO NOTHING
                RETURNING id
                """,
                (
                    event_id,
                    event_type,
                    PAYPAL_MODE,
                    resource_id,
                    paypal_order_id,
                    payload_sha256,
                ),
            )
            inserted = cur.fetchone()
            if not inserted:
                conn.commit()
                return JSONResponse({"ok": True, "status": "duplicate"})

            status = "ignored"
            failure_code = None
            order_id = None
            capture_id = resource_id if event_type.startswith("PAYMENT.CAPTURE.") else None

            if event_type == "PAYMENT.CAPTURE.COMPLETED":
                cur.execute(
                    """
                    SELECT * FROM orders
                    WHERE paypal_order_id=%s AND payment_environment=%s
                    FOR UPDATE
                    """,
                    (paypal_order_id, PAYPAL_MODE),
                )
                order = cur.fetchone()
                if not order:
                    status = "manual_review"
                    failure_code = "order_not_found"
                else:
                    order_id = int(order["id"])
                    try:
                        _, capture_id = _webhook_capture_identity(event, order)
                        # Keep the event for manual review but roll back a failed pass grant.
                        service_order = (
                            pass_checkout.sku_for(order.get("pack"))
                            or (order.get("commercial_snapshot") or {}).get("kind") == "module_pass"
                        )
                        with conn.transaction() if service_order else nullcontext():
                            _fulfill_completed_order(cur, order, capture_id, now())
                    except HTTPException:
                        status = "manual_review"
                        failure_code = "order_conditions_unavailable"
                    except RuntimeError:
                        status = "manual_review"
                        failure_code = "capture_mismatch"
                    else:
                        status = "processed"
            elif event_type == "PAYMENT.CAPTURE.PENDING":
                status = "verified"
            elif event_type in _PAYPAL_MANUAL_REVIEW_EVENTS:
                status = "manual_review"
                failure_code = "payment_state_requires_review"

            cur.execute(
                """
                UPDATE paypal_webhook_events
                SET verification_status=%s, order_id=%s, paypal_capture_id=%s,
                    failure_code=%s, processed_at=now()
                WHERE event_id=%s
                """,
                (status, order_id, capture_id, failure_code, event_id),
            )
            # PostgreSQL needs explicit types for the variadic JSON values, including NULL.
            cur.execute(
                """
                INSERT INTO audit_log (
                    user_id, role, action, entity_type, entity_id,
                    ip, user_agent, meta, created_at
                ) VALUES (
                    NULL, 'system', 'paypal_webhook_processed', 'orders', %s,
                    NULL, 'paypal-webhook',
                    jsonb_build_object(
                        'event_id', %s::text,
                        'event_type', %s::text,
                        'payment_environment', %s::text,
                        'status', %s::text,
                        'failure_code', %s::text
                    ), now()
                )
                """,
                (order_id, event_id, event_type, PAYPAL_MODE, status, failure_code),
            )
            conn.commit()
    response = JSONResponse({"ok": True, "status": status})
    if status == "processed" and order_id:
        # After commit and after the response: billing hand-off never delays
        # or reverses the PayPal acknowledgement.
        response.background = BackgroundTask(handoff_after_payment, order_id)
    return response


def _live_return_origin(request, configured):
    # Login cookies are host-only. Never reflect an arbitrary Host or forwarded header.
    origins = {"qrfacile.it": "https://qrfacile.it", "www.qrfacile.it": "https://www.qrfacile.it"}
    if configured not in origins.values():
        raise HTTPException(503, "Indirizzo di ritorno PayPal Live non configurato")
    hosts = request.headers.getlist("host")
    host = hosts[0].lower().removesuffix(":443") if len(hosts) == 1 else ""
    if host not in origins:
        raise HTTPException(400, "Dominio di pagamento non valido")
    return origins[host]


def _live_checkout_gate(cur, pack, uid):
    """Use current switches in this transaction instead of the UI cache."""
    if pass_checkout.sku_for(pack) in smartcard_sales.PLANS:
        if not PAYPAL_WEBHOOK_ID or not smartcard_sales.enabled("live"):
            raise HTTPException(403, "Vendite SmartCard non attive")
        return
    if PAYPAL_WEBHOOK_ID and pass_checkout.sku_for(pack) and pass_checkout.checkout_enabled("live"):
        if pack == "pass_link":
            _live_checkout_gate(cur, LINK_PACK_KEY, uid)
        return
    if not PAYPAL_WEBHOOK_ID or pack not in ("start", "pro", "plus", LINK_PACK_KEY):
        raise HTTPException(403, "Acquisto Live non disponibile")
    if pack == LINK_PACK_KEY:
        cur.execute("""SELECT count(*) AS n FROM module_switches
                       WHERE key IN ('link','link_sales_it') AND enabled""")
        if cur.fetchone()["n"] != 2:
            raise HTTPException(403, "Vendite Link non attive")
        if not has_link_acceptance(cur, uid):
            raise HTTPException(403, "Apri QRFacile Link e accetta le condizioni prima di acquistare")


def _check_payment_environment(order):
    source = order.get("payment_environment")
    if source != PAYPAL_MODE and not (PAYPAL_MODE == "sandbox" and source in (None, "unknown")):
        raise HTTPException(409, "Ambiente del pagamento diverso da quello corrente")


@router.post("/paypal/start")
def paypal_start(
    request: Request,
    pack: str = Form(...),
    billing_winery_id: int = Form(0),
    csrf_token: str = Form(""),
    fiscal_confirmation: str = Form(""),
    request_key: str = Form(""),
):
    user = require_any_role(request, ("winery", "studio", "admin", "business"))
    require_csrf(request, csrf_token)

    pack = (pack or "").strip().lower()

    role = (user.get("role") or "").lower().strip()
    sku=pass_checkout.sku_for(pack)
    service = _is_service(pack)
    social = sku in smartcard_sales.PLANS
    if social:
        from .business_card_ui import owner
        if not smartcard_sales.enabled(PAYPAL_MODE) or owner(request) != int(user["id"]):
            raise HTTPException(403)
    elif sku and not pass_checkout.checkout_enabled(PAYPAL_MODE):
        raise HTTPException(403,"Piani non acquistabili in questo ambiente")
    if not sku and business_refused(role, pack, is_enabled):
        # Business customers need the billing profile flow (invoice in Danea).
        raise HTTPException(403, "Acquisto non ancora disponibile per questo account")

    data = pass_checkout.product(sku) if sku else get_purchase_pack(pack)

    if not data:
        raise HTTPException(400, "Pacchetto non valido")

    if data.get("disabled") or int(data.get("amount_cents") or 0) <= 0:
        raise HTTPException(400, "Pacchetto non acquistabile online")

    uid = int(user["id"])
    base = _base_url(request)
    if data.get('kind') == 'qr_pack' and role != 'winery':
        return RedirectResponse("/support?subject=Pacchetto%20Studio%20multi-cantina", status_code=303)

    with pg() as conn:
        with conn.cursor(row_factory=dict_row) as cur:

            if PAYPAL_MODE == "live":
                base = _live_return_origin(request, base)
                _live_checkout_gate(cur, pack, uid)
            winery_id = _billing_winery_id(cur, user)

            # Studio: crediti caricati sullo studio
            if role == "studio":
                winery_id = None

            # Admin può scegliere cantina target
            if role == "admin" and int(billing_winery_id or 0):

                cur.execute(
                    """
                    SELECT id
                    FROM wineries
                    WHERE id=%s
                    LIMIT 1
                    """,
                    (int(billing_winery_id),),
                )

                if not cur.fetchone():
                    raise HTTPException(404, "Cantina non trovata")

                winery_id = int(billing_winery_id)

            snapshot = {
                "version": "checkout-2026-12-09", "pack": pack, "name": data["name"],
                "currency": "EUR", "gross_cents": data["amount_cents"], "annual": False,
                "wine_credits": data["wine_credits"], "generic_credits": data["generic_credits"],
            }
            total_cents = int(data['amount_cents'])
            if sku or service or pack == LINK_PACK_KEY and (PAYPAL_MODE == "live" or is_enabled("link_sales_it")):
                stored = load_billing_profile(cur, uid)
                if not stored and role == "winery":
                    # One account, one fiscal identity: reuse the winery's profile.
                    cur.execute("SELECT to_jsonb(w) AS profile FROM wineries w WHERE owner_user_id=%s LIMIT 1", (uid,))
                    stored = billing_profile_from_winery((cur.fetchone() or {}).get("profile") or {})
                try:
                    if not stored:
                        raise HTTPException(422, "Profilo di fatturazione mancante")
                    customer = normalize_billing_profile(stored)
                except HTTPException:
                    return RedirectResponse(
                        ("/app/billing-profile?next=%2Fapp%2Fbusiness-cards&err=" if social else f"/app/billing-profile?next=%2Fapp%2Fpiani%3Fsku%3D{sku}&err=" if sku else "/app/billing-profile?next=/app/billing&err=")
                        + quote_plus("Prima dell'acquisto completa i dati per la fattura."),
                        status_code=303,
                    )
                if PAYPAL_MODE == "live" and customer["country"] != "IT":
                    raise HTTPException(403, "Vendita online disponibile solo in Italia")
                if (sku or PAYPAL_MODE == "live") and (
                    customer["customer_type"] != "company" or fiscal_confirmation != "IT_ORDINARY"
                ):
                    raise HTTPException(422, "Vendita riservata a imprese italiane in regime ordinario")
                customer["vies_valid"] = stored.get("vies_valid")
                try:
                    quote = link_quote(
                        profile=customer,
                        gross_cents=int(data["amount_cents"]),
                        oss_threshold_exceeded=is_enabled("link_oss_threshold_exceeded"),
                        # The price of a service never changes with the customer's country.
                        foreign_enabled=not service and is_enabled("link_sales_foreign"),
                    )
                except HTTPException as exc:
                    return RedirectResponse(_shop_url(pack, err=str(exc.detail)), status_code=303)
                snapshot = {
                    "version": "service-2026-12-28" if service else "link-2026-11-22",
                    "kind": "assisted_service" if service else "link",
                    "pack": pack,
                    "name": data.get("name") or "QR Link 10",
                    "generic_credits": int(data.get("generic_credits") or 0),
                    "wine_credits": 0,
                    **quote,
                    "customer": customer,
                }
                if PAYPAL_MODE == "live":
                    snapshot["fiscal_confirmation"] = fiscal_confirmation
                    if not service:
                        snapshot["legal_versions"] = dict(LINK_LEGAL_DOCUMENTS)
                if sku:
                    snapshot=pass_checkout.freeze(sku,quote,customer)
                    if sku == "link" and PAYPAL_MODE == "live":
                        snapshot["legal_versions"] = dict(LINK_LEGAL_DOCUMENTS)
                    if social:
                        smartcard_sales.check_start(cur, uid, sku, PAYPAL_MODE)
                    pass_checkout.reserve(cur,uid,request_key)
                total_cents = int(snapshot["gross_cents"])
            if data.get('kind') == 'qr_pack':
                if fiscal_confirmation != 'IT_ORDINARY':
                    raise HTTPException(422, 'Conferma i dati fiscali e il totale IVA inclusa prima di acquistare.')
                cur.execute("SELECT to_jsonb(w) AS profile FROM wineries w WHERE id=%s", (winery_id,))
                profile = (cur.fetchone() or {}).get('profile') or {}
                try:
                    customer = normalized_italian_fiscal_profile(profile)
                except HTTPException as exc:
                    return RedirectResponse(
                        f"/app/winery/settings?err={quote_plus(str(exc.detail))}#profilo-fiscale",
                        status_code=303,
                    )
                snapshot = wine_quote(pack, customer['billing_country'], customer['vat'])
                snapshot['customer'] = customer
                snapshot['fiscal_confirmation'] = fiscal_confirmation
                total_cents = snapshot['gross_cents']

            cur.execute(
                """
                INSERT INTO orders (
                  user_id,
                  billing_winery_id,
                  pack,
                  qty,
                  amount_cents,
                  currency,
                  payment_environment,
                  commercial_snapshot,
                  status,
                  created_at
                )
                VALUES (%s,%s,%s,1,%s,'EUR',%s,%s::jsonb,'pending',%s)
                RETURNING id
                """,
                (
                    uid,
                    winery_id,
                    pack,
                    total_cents,
                    PAYPAL_MODE,
                    json.dumps(snapshot),
                    now(),
                ),
            )

            order_id = int(cur.fetchone()["id"])

            conn.commit()

    try:
        return_url = f"{base}/paypal/return?order_id={order_id}"
        cancel_url = f"{base}/paypal/cancel?order_id={order_id}&signature={_cancel_signature(request, order_id)}"
        amount = {"currency_code": "EUR", "value": f"{total_cents / 100:.2f}"}
        if "net_cents" in snapshot:
            amount["breakdown"] = {
                "item_total": {"currency_code": "EUR", "value": f"{snapshot['net_cents'] / 100:.2f}"},
                "tax_total": {"currency_code": "EUR", "value": f"{snapshot['vat_cents'] / 100:.2f}"},
            }
        r = _with_token(lambda token: _paypal_post(
            f"{PAYPAL_BASE}/v2/checkout/orders",
            headers={
                "Authorization": f"Bearer {token}",
                "Content-Type": "application/json",
                "PayPal-Request-Id": f"qrfacile-order-{order_id}",
            },
            json={
                "intent": "CAPTURE",
                "purchase_units": [{
                    "reference_id": str(order_id),
                    "custom_id": str(order_id),
                    "description": f"QRFACILE crediti/servizio {data['name']}",
                    "amount": amount,
                }],
                "application_context": {
                    "brand_name": "QRFACILE",
                    "landing_page": "LOGIN",
                    "user_action": "PAY_NOW",
                    "return_url": return_url,
                    "cancel_url": cancel_url,
                },
            },
            timeout=30,
        ))
        if r.status_code >= 400:
            raise RuntimeError("Creazione ordine PayPal non disponibile")
        pp = r.json()
        if not isinstance(pp, dict):
            raise RuntimeError("Risposta ordine PayPal non valida")
        paypal_id = str(pp.get("id") or "").strip()
        if not paypal_id:
            raise RuntimeError("PayPal non ha restituito un ordine valido")
        links = pp.get("links") or []
        if not isinstance(links, list):
            raise RuntimeError("Link ordine PayPal non validi")
        approve_link = next(
            (link.get("href") for link in links if isinstance(link, dict) and link.get("rel") == "approve"),
            "",
        )
        approve_url = _approve_url(approve_link)
    except (HTTPException, RuntimeError, requests.RequestException, ValueError) as exc:
        return _checkout_error(order_id, exc, pack)

    try:
        with pg() as conn:
            with conn.cursor(row_factory=dict_row) as cur:
                cur.execute(
                    """
                    UPDATE orders
                    SET paypal_order_id=%s
                    WHERE id=%s
                    """,
                    (paypal_id, int(order_id)),
                )
                conn.commit()
    except Exception as exc:
        return _checkout_error(order_id, exc, pack)

    return RedirectResponse(
        approve_url,
        status_code=303,
    )


def _is_service(pack: str | None) -> bool:
    return (get_purchase_pack(pack) or {}).get("kind") == "assisted_service"


def _receipt_url(order, *, duplicate=False):
    if pass_checkout.sku_for(order.get("pack")) in smartcard_sales.PLANS:
        return "/app/business-cards#smartcard"
    if pass_checkout.sku_for(order.get("pack")):
        return f"/app/piani?ordine={int(order['id'])}#ricevuta"
    if duplicate:
        return "/app/billing?msg=Pagamento%20già%20registrato"
    if _is_service(order.get("pack")):
        return _shop_url(order["pack"], msg="Pagamento completato. Trovi il servizio tra i tuoi ordini.")
    return "/app/billing?msg=Pagamento%20completato%2C%20crediti%20caricati"


def _cancel_signature(request: Request, order_id: int) -> str:
    return hmac.new(csrf_token_for_request(request).encode(), f"cancel:{order_id}".encode(), hashlib.sha256).hexdigest()


def _never_charged(order: dict) -> bool:
    """A cancelled order whose capture was never requested: nothing will capture it later."""
    return (order.get("status") == "cancelled" and order.get("paid_at") is None
            and order.get("paypal_capture_requested_at") is None)


@router.get("/paypal/cancel")
def paypal_cancel(request: Request, order_id: int, signature: str):
    user = require_any_role(request, ("winery", "studio", "admin", "business"))
    if not hmac.compare_digest(_cancel_signature(request, order_id), signature):
        raise HTTPException(403, "Conferma di annullamento non valida")
    with pg() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute("""
                UPDATE orders SET status='cancelled' WHERE id=%s AND user_id=%s
                AND status='pending' AND paid_at IS NULL AND paypal_capture_requested_at IS NULL
                AND payment_environment=%s
                RETURNING *
            """, (order_id, int(user["id"]), PAYPAL_MODE))
            cancelled = getattr(cur, "rowcount", 0) == 1
            if not cancelled:
                cur.execute("SELECT * FROM orders WHERE id=%s AND user_id=%s", (order_id, int(user["id"])))
            order = cur.fetchone() or {}
            pack = order.get("pack") if cancelled or _is_smartcard(order.get("pack")) else None
            # The same SmartCard button pressed twice: the first request did the job.
            cancelled = cancelled or pack is not None and _never_charged(order)
    # No capture was ever requested for this order, so nothing was charged.
    # Any other state (paid, being captured) gets no such promise.
    message = {"msg": "Pagamento annullato. Non ti è stato addebitato nulla."} if cancelled else {}
    return RedirectResponse(_shop_url(pack, **message), status_code=303)


@router.get("/paypal/return")
def paypal_return(
    request: Request,
    token: str = "",
    order_id: int = 0,
):
    """
    PayPal ritorna con token = PayPal order id.
    order_id è il nostro id interno passato nella return_url.
    """

    user = require_any_role(request, ("winery", "studio", "admin", "business"))

    uid = int(user["id"])

    paypal_order_id = (token or "").strip()

    if not paypal_order_id:
        raise HTTPException(400, "Token PayPal mancante")

    with pg() as conn:
        with conn.cursor(row_factory=dict_row) as cur:

            if order_id:

                cur.execute(
                    """
                    SELECT *
                    FROM orders
                    WHERE id=%s
                      AND user_id=%s
                    LIMIT 1
                    FOR UPDATE
                    """,
                    (int(order_id), uid),
                )

            else:

                cur.execute(
                    """
                    SELECT *
                    FROM orders
                    WHERE paypal_order_id=%s
                      AND user_id=%s
                    LIMIT 1
                    FOR UPDATE
                    """,
                    (paypal_order_id, uid),
                )

            order = cur.fetchone()

            if not order:
                raise HTTPException(404, "Ordine non trovato")

            saved_paypal_order_id = (order.get("paypal_order_id") or "").strip()
            if not saved_paypal_order_id:
                raise HTTPException(400, "Ordine PayPal non coerente")
            if saved_paypal_order_id != paypal_order_id:
                raise HTTPException(400, "Ordine PayPal non coerente")

            if (order.get("status") or "").lower() == "paid":

                return RedirectResponse(
                    _receipt_url(order, duplicate=True),
                    status_code=303,
                )

            _check_payment_environment(order)
            if (order["status"] == "cancelled" and order.get("paypal_capture_requested_at") is not None
                    and order.get("paid_at") is None):
                # Only a refused capture leaves a cancelled order with its reservation.
                return _refused_reply(order.get("pack"))
            if _is_smartcard(order.get("pack")) and _never_charged(order):
                # Approved in an old PayPal window after the customer started again.
                message = "Questo ordine era già stato annullato: non ti è stato addebitato nulla."
                return RedirectResponse(_shop_url(order["pack"], err=message), status_code=303)
            if order["status"] != "pending":
                raise HTTPException(409, "Ordine non più pagabile")
            terms=load_order_product(order)
            if pass_checkout.sku_for(order.get("pack")):
                sku = pass_checkout.validate(order,terms)
                if sku in smartcard_sales.PLANS and order.get("paypal_capture_requested_at") is None:
                    if now() - int(order["created_at"]) >= 21600:
                        raise HTTPException(409, "Riapri il riepilogo SmartCard.")
                    smartcard_sales.check_start(cur, uid, sku, PAYPAL_MODE, order["id"])
            try:
                token_api = _paypal_token()
            except (HTTPException, requests.RequestException, RuntimeError, ValueError) as exc:
                return _capture_error(int(order["id"]), exc, order.get("pack"),
                                      requested=order.get("paypal_capture_requested_at") is not None)
            reconcile = order.get("paypal_capture_requested_at") is not None
            if not reconcile:
                cur.execute("UPDATE orders SET paypal_capture_requested_at=now() WHERE id=%s", (order["id"],))
            conn.commit()

    try:
        endpoint = f"{PAYPAL_BASE}/v2/checkout/orders/{paypal_order_id}"

        def send(access_token):
            headers = {"Authorization": f"Bearer {access_token}"}
            if reconcile:
                return requests.get(endpoint, headers=headers, timeout=30)
            headers.update({"Content-Type": "application/json", "PayPal-Request-Id": f"qrfacile-capture-{int(order['id'])}"})
            return _paypal_post(endpoint + "/capture", headers=headers, timeout=30)

        r = _with_token(send, token_api)
        if _capture_refused(r):
            return _close_refused_order(int(order["id"]), order.get("pack"))
        if r.status_code >= 400:
            raise RuntimeError("Capture PayPal non disponibile")
        capture_data = r.json()
        if not isinstance(capture_data, dict):
            raise RuntimeError("Risposta capture PayPal non valida")
        status = str(capture_data.get("status") or "").upper()
        if status != "COMPLETED":
            raise RuntimeError("Pagamento PayPal non completato")
        capture_id = validate_capture(capture_data, order)
    except (HTTPException, RuntimeError, requests.RequestException, ValueError) as exc:
        # No capture was dispatched on a definite connection failure, nor executed
        # on a 401 whose token could not be renewed. A later return may reserve it
        # again; ambiguous failures remain reserved.
        requested = reconcile or not (
            isinstance(exc, _TokenNotRenewed)
            or isinstance(exc, requests.RequestException) and _request_not_sent(exc)
        )
        if not requested:
            with pg() as conn:
                with conn.cursor() as cur:
                    cur.execute("""UPDATE orders SET paypal_capture_requested_at=NULL
                                   WHERE id=%s AND status='pending'""", (order["id"],))
                conn.commit()
        return _capture_error(int(order["id"]), exc, order.get("pack"), requested=requested)

    with pg() as conn:
        with conn.cursor(row_factory=dict_row) as cur:

            cur.execute(
                """
                SELECT *
                FROM orders
                WHERE id=%s
                  AND user_id=%s
                FOR UPDATE
                """,
                (int(order["id"]), uid),
            )

            locked_order = cur.fetchone()

            if not locked_order:
                raise HTTPException(404, "Ordine non trovato")

            locked_paypal_order_id = (locked_order.get("paypal_order_id") or "").strip()
            if not locked_paypal_order_id:
                raise HTTPException(400, "Ordine PayPal non coerente")
            if locked_paypal_order_id != paypal_order_id:
                raise HTTPException(400, "Ordine PayPal non coerente")

            if (locked_order.get("status") or "").lower() == "paid":

                conn.commit()

                return RedirectResponse(
                    _receipt_url(locked_order, duplicate=True),
                    status_code=303,
                )

            validate_capture(capture_data, locked_order)
            _fulfill_completed_order(cur, locked_order, capture_id, now())
            conn.commit()

    return RedirectResponse(
        _receipt_url(locked_order),
        status_code=303,
        background=BackgroundTask(handoff_after_payment, int(locked_order["id"])),
    )


@router.get("/paypal/debug", response_class=HTMLResponse)
def paypal_debug(request: Request):
    require_any_role(request, ("admin",))

    mode = PAYPAL_MODE
    configured = bool(PAYPAL_CLIENT_ID and PAYPAL_SECRET)

    return HTMLResponse(
        f"""
        <h1>PayPal debug</h1>
        <p>Mode: <b>{mode}</b></p>
        <p>Base: <b>{PAYPAL_BASE}</b></p>
        <p>Configured: <b>{configured}</b></p>
        """
    )

