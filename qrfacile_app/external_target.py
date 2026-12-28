"""Resolve stored public QR links without fetching the destination."""

import re
from ipaddress import ip_address
from urllib.parse import urlsplit

import idna
from fastapi import HTTPException
from fastapi.responses import RedirectResponse


def external_destination(value: object) -> str | None:
    """Apply the same checks to new destinations and historical payloads."""
    if not isinstance(value, str) or re.search(
        r'[\s\x00-\x1f\x7f\\<>"\ud800-\udfff]|%0[ad]', value, re.IGNORECASE
    ):
        return None
    try:
        parts = urlsplit(value)
        if parts.scheme not in ("http", "https") or not parts.hostname:
            return None
        if parts.username is not None or parts.netloc.endswith(":") or parts.port == 0:
            return None
        host = parts.hostname
        if "%" in host:
            return None
        try:
            address = ip_address(host)
        except ValueError:
            host = (
                idna.encode(host, uts46=True, std3_rules=True).decode("ascii").lower()
            )
            labels = host.rstrip(".").split(".")
            if len(labels) < 2 or labels[-1] in {"localhost", "local", "internal"}:
                return None
            if re.fullmatch(r"(?:[0-9]+|0x[0-9a-f]*)", labels[-1]):
                return None
        else:
            if not address.is_global or address.is_multicast:
                return None
            if address.version == 6:
                host = f"[{address}]"
        port = f":{parts.port}" if parts.port is not None else ""
        return parts._replace(netloc=host + port).geturl()
    except (ValueError, UnicodeError):
        return None


def external_redirect(cur, slug: str) -> RedirectResponse:
    # Called only after the wine lookup misses. An incomplete wine still owns its slug.
    cur.execute(
        """
        SELECT qi.qr_type, qi.status, qi.payload, qi.id,
               EXISTS (SELECT 1 FROM qr_wines qw WHERE qw.qr_item_id = qi.id) AS has_wine
        FROM qr_items qi WHERE qi.slug = %s LIMIT 2
        """,
        (slug,),
    )
    rows = cur.fetchall()
    if len(rows) == 1:
        row = rows[0]
        if (
            row["qr_type"] == "external"
            and row["status"] == "attiva"
            and not row["has_wine"]
        ):
            payload = row["payload"]
            target = (
                external_destination(payload.get("url"))
                if isinstance(payload, dict)
                else None
            )
            from .shield.urls import allowed
            if target and allowed(cur,row.get("id"),target):
                return RedirectResponse(
                    target,
                    status_code=302,
                    headers={
                        "Cache-Control": "no-store",
                        "Referrer-Policy": "no-referrer",
                        "X-Robots-Tag": "noindex, nofollow",
                    },
                )
    raise HTTPException(404, "QR not found")
