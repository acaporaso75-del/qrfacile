"""Single-payment products. Never issue Wine or generic credits for a pass."""

import os
import re
from datetime import datetime, timezone
from fastapi import HTTPException
from . import smartcard_sales as social
from .module_plans import CATALOG, expiry, production, preview, serialize

PRODUCTS = {**CATALOG, **social.PLANS}
VERSION = "plans-2026-12-27"
PREFIX = "pass_"


def sku_for(pack):
    return (
        pack[len(PREFIX) :]
        if isinstance(pack, str)
        and pack.startswith(PREFIX)
        and pack[len(PREFIX) :] in PRODUCTS
        else None
    )


def checkout_enabled(mode):
    return os.getenv("QRFACILE_PASS_CHECKOUT") == "1" and (
        (mode == "live" and production() and os.getenv("PAYPAL_MODE") == "live")
        or (mode == "sandbox" and preview())
    )


def product(sku):
    plan = PRODUCTS[sku]
    return {
        "name": plan.name + " · " + plan.unit,
        "amount_cents": plan.cents,
        "kind": "module_pass",
        "wine_credits": 0,
        "generic_credits": 0,
    }


def freeze(sku, quote, customer):
    plan = PRODUCTS[sku]
    if (
        customer.get("country") != "IT"
        or customer.get("customer_type") != "company"
        or quote.get("category") != "it"
        or quote.get("gross_cents") != plan.cents
        or quote["net_cents"] + quote["vat_cents"] != plan.cents
    ):
        raise HTTPException(422, "Prezzo o profilo di fatturazione non valido")
    return {
        **quote,
        **product(sku),
        "pack": PREFIX + sku,
        "version": VERSION,
        "customer": customer,
        "currency": "EUR",
        "fiscal_confirmation": "IT_ORDINARY",
        "sku": sku,
        "months": plan.months,
        "auto_renew": False,
        "qr": plan.qr,
        "ai": plan.ai,
        "team": plan.team,
    }


def validate(order, snapshot):
    sku = sku_for(order["pack"])
    if (
        not sku
        or order.get("currency") != "EUR"
        or order.get("qty") != 1
        or order.get("payment_environment") not in ("live", "sandbox")
        or order["amount_cents"] != PRODUCTS[sku].cents
        or snapshot.get("kind") != "module_pass"
        or snapshot.get("version") != VERSION
        or snapshot.get("sku") != sku
        or snapshot.get("auto_renew") is not False
        or snapshot.get("annual")
        or snapshot.get("legacy_plan_days")
        or snapshot.get("generic_credits")
        or snapshot.get("wine_credits")
        or snapshot.get("currency") != "EUR"
        or snapshot.get("gross_cents") != order["amount_cents"]
        or snapshot.get("pack") != order["pack"]
        or snapshot.get("fiscal_confirmation") != "IT_ORDINARY"
        or any(
            snapshot.get(k) != getattr(PRODUCTS[sku], k)
            for k in ("months", "qr", "team", "ai")
        )
    ):
        raise HTTPException(409, "Condizioni servizio incoerenti")
    return sku


def reserve(cur, uid, token):
    if not isinstance(token, str) or not re.fullmatch("[0-9a-f]{32}", token):
        raise HTTPException(422, "Riapri il riepilogo del piano")
    cur.execute(
        "INSERT INTO module_checkout_requests(owner_id,request_key) VALUES(%s,%s) ON CONFLICT DO NOTHING RETURNING owner_id",
        (uid, token),
    )
    if not cur.fetchone():
        raise HTTPException(
            409, "Pagamento già avviato. Controlla gli ordini prima di riprovare."
        )


def sandbox_receiver():
    # The signed webhook listener uses the shared staging origin. It cannot start sales.
    return (
        os.getenv("QRFACILE_PASS_RECEIVER") == "1"
        and os.getenv("APP_ENV") == "staging"
        and os.getenv("PAYPAL_MODE") == "sandbox"
    )


def fulfill(cur, order, snapshot, paid_timestamp):
    sku = validate(order, snapshot)
    uid = order["user_id"]
    env = order["payment_environment"]
    if sku in social.PLANS:
        if env != os.getenv("PAYPAL_MODE") or not (social.enabled(env) or sandbox_receiver()):
            raise HTTPException(409, "Ambiente SmartCard incoerente")
        return social.grant(cur, order, sku, paid_timestamp)
    if env != os.getenv("PAYPAL_MODE") or not (
        (env == "live" and production())
        or (env == "sandbox" and (preview() or sandbox_receiver()))
    ):
        raise HTTPException(409, "Ambiente del servizio incoerente")
    serialize(cur, uid)
    start = datetime.fromtimestamp(paid_timestamp, tz=timezone.utc)
    cur.execute(
        """INSERT INTO module_passes(owner_id,sku,source,request_key,amount_cents,starts_at,ends_at)
        VALUES(%s,%s,%s,%s,%s,%s,%s)""",
        (
            uid,
            sku,
            "paypal_" + env,
            "order:" + str(order["id"]),
            order["amount_cents"],
            start,
            expiry(sku, start),
        ),
    )
