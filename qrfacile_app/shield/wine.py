"""Opt-in, locally authenticated copies of approved active wine labels."""

import hashlib
import hmac
import json
import os
import re
from contextlib import nullcontext

from fastapi import HTTPException, Request
from fastapi.responses import HTMLResponse
from psycopg.errors import SerializationFailure
from psycopg.types.json import Jsonb

from . import flag, mode
from .events import emit

ALREADY_APPROVED = (
    "Questa approvazione non è stata salvata: nello stesso momento è cambiato il registro di un’approvazione "
    "precedente. Può succedere se hai già approvato questa etichetta da un’altra pagina, se il suo incidente "
    "è stato chiuso o se il suo avviso era in consegna. Riapri il riesame, controlla l’etichetta e, se serve, "
    "approva di nuovo."
)


def enabled():
    return mode() == "ENFORCE" and flag("WINE_ENABLED")


def identity(row):
    return [
        str(row[k])
        for k in (
            "owner_user_id",
            "winery_id",
            "qr_item_id",
            "wine_id",
            "slug",
            "vintage",
            "lot",
        )
    ]


def canonical(value):
    return json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode()


def seal(data, actor, revision):
    key = os.environ.get("SHIELD_WINE_KEY", "").encode()
    if len(key) < 32:
        raise HTTPException(503, "Archivio etichette non disponibile")
    return hmac.digest(
        key, canonical(["wine-v1", revision, actor, data]), "sha256"
    ).hex()


def current(cur, row, locale):
    """Called only after live lookup. Never resurrect suspended labels."""
    if row["status"] != "attiva":
        return None
    cur.execute(
        """SELECT id,actor,data,signature FROM shield_wine_labels
        WHERE qr=%s AND tenant=%s ORDER BY id DESC LIMIT 2""",
        (row["qr_item_id"], row["owner_user_id"]),
    )
    versions = cur.fetchall()
    if not versions:
        return None
    if row["qr_owner"] != row["owner_user_id"]:
        raise HTTPException(503, "Etichetta temporaneamente non disponibile")
    for v in versions:
        data = v["data"]
        expected = seal(data, v["actor"], v["id"])
        if not hmac.compare_digest(expected.encode(), v["signature"].encode()):
            continue
        if data["identity"] != identity(row):
            # A different lot or reassignment needs its own approval.
            return None
        return HTMLResponse(
            data["pages"][locale],
            headers={
                "Cache-Control": "no-store",
                "Referrer-Policy": "no-referrer",
                "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'",
            },
        )
    raise HTTPException(503, "Etichetta temporaneamente non disponibile")


def candidate(db, slug, actor):
    from .. import public

    if not enabled() or not re.fullmatch(r"[a-zA-Z0-9_-]{1,128}", slug):
        raise HTTPException(404)
    pages = {}
    for lang in public.SUPPORTED_LOCALES:
        req = Request(
            {
                "type": "http",
                "path": "/e/" + slug,
                "headers": [],
                "query_string": ("lang=" + lang).encode(),
            }
        )
        result = public._render_label_page(
            req, slug, preview=False, capture=nullcontext(db)
        )
        if not isinstance(result, tuple):
            raise HTTPException(409)
        row, html = result
        pages[lang] = html
    operator = db.execute(
        "SELECT admin_active_winery_id AS active FROM users WHERE id=%s AND role='admin'",
        (actor,),
    ).fetchone()
    if not operator or (operator["active"] and operator["active"] != row["winery_id"]):
        raise HTTPException(403)
    if row["qr_owner"] != row["owner_user_id"] or not row["owner_user_id"]:
        raise HTTPException(409)
    data = {"identity": identity(row), "pages": pages}
    return data, hashlib.sha256(canonical(data)).hexdigest()


def approve(db, slug, actor, expected):
    data, fp = candidate(db, slug, actor)
    if not hmac.compare_digest(fp.encode(), expected.encode()):
        raise HTTPException(409, "Contenuto cambiato. Ripetere il riesame.")
    tenant, winery, qr, wine = map(int, data["identity"][:4])
    cur = db.cursor()
    try:
        # Winery, QR, wine: the one lock order written in services/invitations.py. These locks still
        # stop every change of the three rows, but not a new row that only refers to them.
        cur.execute("SELECT id FROM wineries WHERE id=%s FOR NO KEY UPDATE", (winery,))
        cur.execute("SELECT id FROM qr_items WHERE id=%s FOR NO KEY UPDATE", (qr,))
        cur.execute("SELECT id FROM qr_wines WHERE id=%s FOR NO KEY UPDATE", (wine,))
    except SerializationFailure as exc:
        # One of them changed after the page was rendered in this transaction.
        raise HTTPException(409, "Contenuto cambiato. Ripetere il riesame.") from exc
    cur.execute(
        """SELECT q.id FROM qr_items q JOIN qr_wines v ON v.qr_item_id=q.id
        JOIN wineries w ON w.id=v.winery_id WHERE q.id=%s AND q.slug=%s
        AND q.status='attiva' AND q.owner_user_id=w.owner_user_id AND w.owner_user_id=%s AND w.id=%s AND v.id=%s""",
        (qr, slug, tenant, winery, wine),
    )
    if not cur.fetchone():
        raise HTTPException(409)
    revision = db.execute(
        "SELECT nextval('shield_wine_labels_id_seq') AS id"
    ).fetchone()["id"]
    cur.execute(
        """INSERT INTO shield_wine_labels(id,tenant,qr,actor,data,signature)
        VALUES(%s,%s,%s,%s,%s,%s)""",
        (revision, tenant, qr, actor, Jsonb(data), seal(data, actor, revision)),
    )
    try:
        emit(cur, "ADMIN_REVIEW", "WINE_APPROVED", "PINNED", tenant, qr, actor=actor)
    except SerializationFailure as exc:
        # The event this approval would update, or its delivery, changed after our snapshot: the same admin
        # approved this label while we waited for the locks, somebody closed the event, or the worker sent it.
        # The caller's transaction is rolled back, so the version inserted above is not kept.
        raise HTTPException(409, ALREADY_APPROVED) from exc
    return revision
