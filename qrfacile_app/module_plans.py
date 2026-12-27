"""Manual module access. Sandbox receipts are separate from orders and credits."""

import calendar
import re
import os
from dataclasses import dataclass
from datetime import timedelta
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from psycopg.rows import dict_row

ROME = ZoneInfo("Europe/Rome")


@dataclass(frozen=True)
class Plan:
    name: str
    cents: int
    months: int
    qr: int
    unit: str
    ai: int = 0
    team: int = 0


CATALOG = {
    "link": Plan("Link dinamico", 490, 12, 1, "anno per QR"),
    "marketing": Plan("Marketing", 990, 1, 10, "mese · 10 campagne"),
    "vcard": Plan("Biglietti", 990, 12, 1, "anno per collaboratore", team=1),
    "menu": Plan("Menù", 4900, 12, 1, "anno per locale"),
    "events": Plan("Eventi", 990, 0, 1, "evento"),
    "quiz": Plan("Quiz", 990, 1, 0, "mese"),
    "warehouse": Plan("Magazzino", 9900, 12, 100, "anno per azienda · 100 QR"),
    "ai": Plan("Grafica AI", 490, 0, 0, "grafica scelta · una tantum", ai=1),
    "business": Plan("Business", 990, 1, 20, "mese · statistiche base", 2, 3),
    "professional": Plan(
        "Professional", 2490, 1, 100, "mese · statistiche avanzate", 10, 10
    ),
}
TRIAL = "professional"
BUNDLES = ("business", "professional")
MODULES = frozenset(CATALOG) - set(BUNDLES) - {"ai"}


def production():
    return (
        os.getenv("QRFACILE_PLANS") == "1"
        and os.getenv("APP_ENV") == "production"
        and os.getenv("APP_BASE_URL")
        in {"https://qrfacile.it", "https://www.qrfacile.it"}
    )


def enabled():
    return production() or preview()


def private_origin():
    origin = os.getenv("QRFACILE_PRIVATE_ORIGIN", "")
    return (
        origin
        if re.fullmatch(r"https://[a-z0-9-]+[.][a-z0-9-]+[.]ts[.]net", origin)
        else ""
    )


def preview():
    return (
        os.getenv("QRFACILE_PLAN_PREVIEW") == "1"
        and os.getenv("APP_ENV") == "staging"
        and os.getenv("PAYPAL_MODE") == "sandbox"
        and os.getenv("APP_BASE_URL") == private_origin()
        and bool(private_origin())
    )


def month(start, n):
    local = start.astimezone(ROME)
    y, m = divmod(local.month - 1 + n, 12)
    year = local.year + y
    return local.replace(
        year=year, month=m + 1, day=min(local.day, calendar.monthrange(year, m + 1)[1])
    )


def expiry(sku, start):
    if sku == "trial":
        return start + timedelta(days=90)
    return month(start, CATALOG[sku].months) if CATALOG[sku].months else None


def serialize(cur, uid):
    cur.execute("SELECT pg_advisory_xact_lock(hashtext('module-pass'), %s)", (uid,))
    cur.execute("SELECT current_database() AS name,clock_timestamp() AS ts")
    row = cur.fetchone()
    if row["name"] != ("qrfacile_db" if production() else "qrfacile_staging_db"):
        raise HTTPException(503)
    return row["ts"]


def grant(conn, uid, sku, token):
    if (
        not enabled()
        or (
            sku != "trial"
            and (not preview() or os.getenv("QRFACILE_PASS_CHECKOUT") == "1")
        )
        or sku not in (*CATALOG, "trial")
    ):
        raise HTTPException(404)
    with conn.cursor(row_factory=dict_row) as cur:
        start = serialize(cur, uid)
        cur.execute(
            """INSERT INTO module_passes(owner_id,sku,source,request_key,amount_cents,starts_at,ends_at)
            VALUES(%s,%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING RETURNING id""",
            (
                uid,
                sku,
                "trial" if sku == "trial" else "simulation",
                token,
                0 if sku == "trial" else CATALOG[sku].cents,
                start,
                expiry(sku, start),
            ),
        )
        return cur.fetchone() is not None


def fits(sku, kind, used):
    code = TRIAL if sku == "trial" else sku
    plan = CATALOG[code]
    if kind == "ai":
        return used["ai"] < plan.ai
    if kind not in MODULES or (code != kind and code not in BUNDLES):
        return False
    if kind == "vcard" and used["team"] >= plan.team:
        return False
    return code == "quiz" or used["qr"] < plan.qr


def allocate(conn, uid, kind, resource, *, legacy_link=False):
    """Call inside the same transaction as the first publication. Never touch Wine."""
    if not enabled() or kind == "wine":
        return False
    if kind not in MODULES | {"ai"} or not resource:
        raise HTTPException(422)
    with conn.cursor(row_factory=dict_row) as cur:
        now = serialize(cur, uid)
        cur.execute(
            """SELECT 1 FROM module_allocations a JOIN module_passes p ON p.id=a.pass_id
         WHERE p.owner_id=%s AND a.kind=%s AND a.resource=%s""",
            (uid, kind, str(resource)),
        )
        if cur.fetchone():
            return True
        cur.execute(
            """SELECT * FROM module_passes WHERE owner_id=%s ORDER BY
        CASE WHEN sku='trial' THEN 0 WHEN sku IN ('professional','business') THEN 1 ELSE 2 END,id""",
            (uid,),
        )
        passes = cur.fetchall()
        if not passes:
            if production() and not (kind == "link" and legacy_link):
                raise HTTPException(403, "Avvia la prova gratuita dal Centro Moduli.")
            return False
        for row in passes:
            start = row["starts_at"]
            if now < start or (row["ends_at"] and now >= row["ends_at"]):
                continue
            reset = start
            if row["sku"] == "trial":
                for n in (1, 2, 3):
                    if month(start, n) <= now:
                        reset = month(start, n)
            cur.execute(
                """SELECT count(*) FILTER(WHERE kind!='ai') AS qr,
                count(*) FILTER(WHERE kind='vcard') AS team,
                count(*) FILTER(WHERE kind='ai' AND allocated_at>=%s) AS ai
                FROM module_allocations WHERE pass_id=%s""",
                (reset, row["id"]),
            )
            if fits(row["sku"], kind, cur.fetchone()):
                cur.execute(
                    "INSERT INTO module_allocations(pass_id,kind,resource,allocated_at) VALUES(%s,%s,%s,%s)",
                    (row["id"], kind, str(resource), now),
                )
                return True
        if kind == "link" and legacy_link:
            return False
        raise HTTPException(
            403,
            "Prova conclusa o limite raggiunto. Consulta Piani e prezzi nel Centro Moduli. Nessun addebito.",
        )
