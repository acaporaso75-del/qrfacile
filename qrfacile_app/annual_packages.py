"""Annual creation allowance; never controls the lifetime of existing labels."""
from calendar import monthrange
from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP

from fastapi import HTTPException

from qrfacile_app.pricing_config import HISTORIC_ENTITLEMENTS, get_purchase_pack, italian_price_breakdown


# Ignore only formatting characters introduced by copy/paste. Keep leading zeros.
_VAT_FORMATTING = str.maketrans("", "", "\u00ad\u200b\u200c\u200d\u200e\u200f\u2060\ufeff")


def compact_vat(value: str) -> str:
    return "".join((value or "").translate(_VAT_FORMATTING).split())


def italian_vat_digits(value: str) -> str:
    compact = compact_vat(value)
    return compact[2:] if compact[:2].lower() == "it" else compact


def italian_vat_is_well_formed(value: str) -> bool:
    digits = italian_vat_digits(value)
    if len(digits) != 11 or not digits.isascii() or not digits.isdigit() or len(set(digits)) == 1:
        return False
    total = sum(int(digits[index]) for index in range(0, 10, 2))
    for index in range(1, 10, 2):
        doubled = int(digits[index]) * 2
        total += doubled - 9 if doubled > 9 else doubled
    return (10 - total % 10) % 10 == int(digits[-1])


def checked_italian_vat(value: str) -> str:
    digits = italian_vat_digits(value)
    if digits and not (digits.isascii() and digits.isdigit()):
        raise HTTPException(422, "Partita IVA non valida. Inserisci solo le 11 cifre, con o senza IT, senza punti o trattini.")
    if len(digits) != 11:
        raise HTTPException(422, f"Partita IVA non valida. Hai inserito {len(digits)} cifre. Ne servono 11, compresi gli eventuali zeri iniziali. IT è facoltativo.")
    if not italian_vat_is_well_formed(digits):
        raise HTTPException(422, "Partita IVA non valida. Le 11 cifre non superano il controllo finale. Ricontrolla il numero sul documento originale.")
    return digits


def anniversary(timestamp: int, years: int = 1) -> int:
    start = datetime.fromtimestamp(timestamp, timezone.utc)
    year = start.year + years
    return int(start.replace(year=year, day=min(start.day, monthrange(year, start.month)[1])).timestamp())


def annual_quote(pack: str, country: str, vat: str) -> dict:
    data = get_purchase_pack(pack)
    if not data or not data.get('annual'):
        raise HTTPException(400, 'Pacchetto annuale non valido')
    # Foreign/special fiscal cases need a reviewed quote, not a guessed exemption.
    normalized_vat = italian_vat_digits(vat)
    if country.strip().upper() != 'IT' or not italian_vat_is_well_formed(vat):
        raise HTTPException(422, 'Dati fiscali da verificare: richiedi un preventivo per il tuo paese o regime IVA.')
    net = int(data['amount_cents'])
    tax = int((Decimal(net) * Decimal('0.22')).quantize(Decimal('1'), rounding=ROUND_HALF_UP))
    return {
        'version': 'wine-annual-2026-10-25', 'pack': pack, 'name': data['name'],
        'annual': True, 'wine_credits': data['wine_credits'], 'generic_credits': 0,
        'net_cents': net, 'vat_cents': tax, 'vat_rate': '22',
        'gross_cents': net + tax, 'currency': 'EUR', 'billing_country': 'IT',
        'vat_number': normalized_vat,
        'renewal': 'manual', 'period_months': 12,
    }


def wine_quote(pack: str, country: str, vat: str) -> dict:
    data = get_purchase_pack(pack)
    if not data or data.get("kind") != "qr_pack" or data.get("disabled"):
        raise HTTPException(400, "Pacchetto Wine non acquistabile")
    if country != "IT" or not italian_vat_is_well_formed(vat):
        raise HTTPException(422, "Profilo fiscale italiano ordinario richiesto")
    return {
        "version": "wine-2026-12-09", "pack": pack, "name": data["name"],
        "annual": False, "wine_credits": data["wine_credits"], "generic_credits": 0,
        "currency": "EUR", "billing_country": country, "vat_number": vat,
        "renewal": "none", "period_months": None,
        **italian_price_breakdown(data["amount_cents"]),
    }


def load_order_product(order: dict) -> dict:
    snapshot = order.get('commercial_snapshot')
    if snapshot:
        if snapshot.get('pack') != order.get('pack') or snapshot.get('gross_cents') != int(order['amount_cents']):
            raise HTTPException(409, 'Condizioni ordine incoerenti')
        return snapshot
    terms = HISTORIC_ENTITLEMENTS.get((order.get("pack"), order.get("amount_cents")))
    if not terms or order.get("qty", 1) != 1 or order.get("currency", "EUR") != "EUR":
        raise HTTPException(409, "Condizioni ordine mancanti o non verificabili")
    wine, generic, days = terms
    return {"wine_credits": wine, "generic_credits": generic, "annual": False,
            "amount_cents": order["amount_cents"], "legacy_plan_days": days}


def fulfill_legacy_plan(cur, order: dict, paid_at: int, days: int) -> None:
    # Historical one-off payments included a fixed term, with no recurring charge.
    user_id, winery_id = order["user_id"], order.get("billing_winery_id")
    cur.execute("SELECT id FROM users WHERE id=%s FOR UPDATE", (user_id,))
    cur.execute("""
        SELECT id, expires_at FROM subscriptions
        WHERE user_id=%s AND COALESCE(winery_id,0)=COALESCE(%s,0) AND status='active'
        ORDER BY expires_at DESC LIMIT 1 FOR UPDATE
    """, (user_id, winery_id))
    existing = cur.fetchone()
    seconds = days * 86400
    if existing:
        end = max(paid_at, int(existing["expires_at"] or 0)) + seconds
        cur.execute("""UPDATE subscriptions SET plan=%s, expires_at=%s,
                       source_order_id=%s, updated_at=%s WHERE id=%s""",
                    (order["pack"], end, order["id"], paid_at, existing["id"]))
    else:
        cur.execute("""INSERT INTO subscriptions (user_id, winery_id, plan, status,
                    starts_at, expires_at, source_order_id, created_at, updated_at)
                    VALUES (%s,%s,%s,'active',%s,%s,%s,%s,%s)""",
                    (user_id, winery_id, order["pack"], paid_at, paid_at + seconds,
                     order["id"], paid_at, paid_at))


def grant_annual_units(cur, *, user_id: int, order_id: int, units: int, paid_at: int):
    cur.execute(
        """INSERT INTO credit_ledger
        (user_id, credit_type, delta, reason, ref_table, ref_id, created_at, expires_at)
        VALUES (%s, 'wine', %s, 'annual_purchase', 'orders', %s, %s, %s)""",
        (user_id, units, order_id, paid_at, anniversary(paid_at)),
    )


def validate_capture(payload: dict, order: dict) -> str:
    try:
        if len(payload['purchase_units']) != 1:
            raise ValueError('purchase unit count')
        captures = payload['purchase_units'][0]['payments']['captures']
        if len(captures) != 1:
            raise ValueError('capture count')
        capture = captures[0]
        if not isinstance(capture, dict):
            raise ValueError('invalid capture')
        expected = Decimal(int(order['amount_cents'])) / 100
        if (payload.get('id') != order['paypal_order_id']
            or payload.get('status') != 'COMPLETED'
            or capture.get('status') != 'COMPLETED'
            or capture['amount']['currency_code'] != order['currency']
            or Decimal(capture['amount']['value']) != expected
            or not capture.get('id')):
            raise ValueError('capture mismatch')
        return str(capture['id'])
    except (KeyError, IndexError, TypeError, ValueError, ArithmeticError) as exc:
        raise RuntimeError('Importo o valuta PayPal non coerente con ordine') from exc
