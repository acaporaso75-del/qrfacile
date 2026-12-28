"""Scan statistics for module QR codes.

Only aggregated counters are stored: per QR, per day and, at the
"detailed" level, per hour, device category and primary language.
No IP address, no full user agent, no cookie, no identifier.
"""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta

from psycopg.rows import dict_row

STATS_LEVELS = ("none", "counts", "detailed")

_UPSERT = """
INSERT INTO qr_scan_daily (qr_item_id, day, hour, device, lang, scans)
VALUES (%s, %s, %s, %s, %s, 1)
ON CONFLICT (qr_item_id, day, hour, device, lang)
DO UPDATE SET scans = qr_scan_daily.scans + 1
"""


def device_category(user_agent: str) -> str:
    ua = (user_agent or "").lower()
    if not ua:
        return "other"
    if "ipad" in ua or "tablet" in ua or ("android" in ua and "mobile" not in ua):
        return "tablet"
    if "iphone" in ua or "ipod" in ua:
        return "iphone"
    if "android" in ua:
        return "android"
    if any(token in ua for token in ("windows", "macintosh", "x11", "linux", "cros")):
        return "computer"
    return "other"


def primary_language(accept_language: str) -> str:
    first = (accept_language or "").split(",", 1)[0].strip().lower()
    match = re.match(r"^([a-z]{2})(?:[-_][a-z0-9]+)*(?:;.*)?$", first)
    return match.group(1) if match else ""


def record_scan(cur, *, qr_item_id: int, level: str, user_agent: str, accept_language: str, now: datetime) -> None:
    if level not in ("counts", "detailed"):
        return
    if level == "detailed":
        key = (now.hour, device_category(user_agent), primary_language(accept_language))
    else:
        key = (-1, "", "")
    cur.execute(_UPSERT, (int(qr_item_id), now.date(), *key))


def summary(cur, *, qr_item_id: int, days: int = 30, today: date | None = None) -> dict:
    since = (today or date.today()) - timedelta(days=max(1, int(days)) - 1)
    params = (int(qr_item_id), since)

    # Own cursor: the result must not depend on the caller's row format.
    with cur.connection.cursor(row_factory=dict_row) as rows:

        def grouped(column: str, where: str, order: str) -> list[tuple]:
            rows.execute(
                f"SELECT {column} AS k, SUM(scans)::int AS n FROM qr_scan_daily "
                f"WHERE qr_item_id=%s AND day>=%s AND {where} GROUP BY {column} ORDER BY {order}",
                params,
            )
            return [(row["k"], int(row["n"])) for row in rows.fetchall()]

        by_day = grouped("day", "TRUE", "k")
        return {
            "total": sum(n for _, n in by_day),
            "by_day": by_day,
            "by_device": grouped("device", "device <> ''", "n DESC, k"),
            "by_lang": grouped("lang", "lang <> ''", "n DESC, k"),
            "by_hour": grouped("hour", "hour >= 0", "k"),
        }
