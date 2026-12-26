"""Resolve a recorded historical URL only after the canonical route missed."""
import re

from fastapi.responses import RedirectResponse


def historic_redirect(cur, prefix, slug, lang):
    if prefix not in ("e", "r") or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", slug):
        return None
    cur.execute(
        """SELECT q.slug, q.qr_type, q.status,
                  EXISTS(SELECT 1 FROM qr_items other WHERE other.slug=%s AND other.id<>q.id) AS collision
           FROM qr_items q WHERE q.public_path=%s LIMIT 2""",
        (slug, f"/{prefix}/{slug}"),
    )
    rows = cur.fetchall()
    if len(rows) != 1:
        return None
    row = rows[0]
    target = row["slug"] or ""
    if (row["status"] != "attiva" or row["collision"]
            or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", target)):
        return None
    if prefix == "r" and target != slug:
        return None
    if prefix == "e" and target == slug:
        return None
    if row["qr_type"] == "cantina":
        location = f"/e/{target}"
        if lang in ("it", "en"):
            location += "?lang=" + lang
    elif prefix == "r" and row["qr_type"] == "external":
        location = f"/d/{target}"
    else:
        return None
    return RedirectResponse(location, status_code=302, headers={"Cache-Control": "no-store"})
