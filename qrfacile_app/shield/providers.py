"""Offline adapters. No sockets, API keys, or network fallback."""

import json
from urllib.parse import urlsplit

from . import digest
from .urls import normalize


def phishtank(cur, stream):
    """Import an administrator-supplied verified JSON snapshot into local denial rules."""
    data = stream.read((64 << 20) + 1)
    if len(data) > 64 << 20:
        raise ValueError("Snapshot too large")
    rows = json.loads(data)
    if not isinstance(rows, list) or len(rows) > 200000:
        raise ValueError("Invalid snapshot")
    entries = set()
    for row in rows:
        if row.get("verified") == "yes" and row.get("online") == "yes":
            value = normalize(row.get("url"))
            if value:
                entries.add((digest(value),))
    if not entries:
        raise ValueError("Empty feed")
    cur.executemany(
        """INSERT INTO shield_rules(tenant,digest,decision,expires,actor)
        VALUES(0,%s,'BLOCKED','infinity',0) ON CONFLICT DO NOTHING""",
        sorted(entries),
    )
    return len(entries)


class WebRiskFixture:
    """Parse synthetic Lookup replies only. A no-match is not a trusted approval."""

    def __init__(self, replies):
        self.replies = replies

    def __call__(self, target):
        p = urlsplit(target)
        if (
            not (p.hostname or "").endswith(".example")
            or p.query
            or p.fragment
            or p.username
        ):
            return "DOWN"
        response = self.replies.get(target)
        if not isinstance(response, dict):
            return "DOWN"
        threat = response.get("threat")
        if threat and set(threat.get("threatTypes", [])) & {
            "MALWARE",
            "SOCIAL_ENGINEERING",
            "UNWANTED_SOFTWARE",
        }:
            return "BLOCKED"
        return "UNKNOWN"
