import hashlib
import hmac
import os
import time
import uuid
from urllib.parse import urlsplit

import requests

from . import digest, flag

LEVELS = dict.fromkeys(
    [
        "MALWARE_DETECTED",
        "PHISHING_DETECTED",
        "QR_BLOCKED",
        "ACCOUNT_ABUSE",
        "CLAMAV_OFFLINE",
        "SIGNATURES_OUTDATED",
        "REPUTATION_SERVICE_DOWN",
        "SCAN_QUEUE_OVERLOAD",
    ],
    "P2",
)
LEVELS.update(
    ADMIN_REVIEW="P4",
    UPLOAD_REJECTED="P3",
    UPLOAD_QUARANTINED="P3",
    URL_SUSPICIOUS="P3",
    DOMAIN_REPUTATION_ALERT="P1",
    SECURITY_RECOVERED="P4",
)


def emit(cur, kind, reason, action, tenant=0, qr=None, file=None, actor=None):
    # Operational alarms are per outage window, not per incoming file.
    subject = (tenant, qr, file, actor)
    if kind in {"CLAMAV_OFFLINE", "SIGNATURES_OUTDATED", "REPUTATION_SERVICE_DOWN"}:
        subject = (0, None, None, None)
        tenant, qr, file, actor = subject
    key = digest(str((subject, kind, reason, action, int(time.time() // 900))))
    cur.execute(
        """INSERT INTO shield_events(id,tenant,qr,file_id,kind,severity,reason,action,actor,dedup)
        VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
        ON CONFLICT(dedup) DO UPDATE SET repeats=shield_events.repeats+1 RETURNING id""",
        (
            uuid.uuid4(),
            tenant,
            qr,
            file,
            "SHIELD_" + kind,
            LEVELS[kind],
            reason,
            action,
            actor,
            key,
        ),
    )
    event = cur.fetchone()["id"]
    if flag("MARTA_ENABLED"):
        cur.execute(
            "INSERT INTO shield_outbox(event_id) VALUES(%s) ON CONFLICT DO NOTHING",
            (event,),
        )
    return event


def payload(event):
    key = os.environ["SHIELD_PSEUDONYM_KEY"].encode()
    if len(key) < 32:
        raise ValueError("Missing pseudonym key")
    ref = str(event["id"])
    return {
        "event_id": ref,
        "correlation_id": ref,
        "occurred_at": event["ts"].isoformat(),
        "environment": os.environ["APP_ENV"],
        "service": "qrfacile",
        "severity": event["severity"],
        "tenant": hmac.new(
            key, str(event["tenant"]).encode(), hashlib.sha256
        ).hexdigest()[:20],
        "qr_id": event["qr"],
        "file_id": str(event["file_id"] or ""),
        "incident": event["kind"],
        "reason": event["reason"],
        "action": event["action"],
        "proposed_action": "REVIEW",
        "status": "CLOSED" if event["closed_at"] else "OPEN",
        "admin_path": "/admin/shield?q=" + ref,
        "channels": ["control_room", "worklist"],
        "delivery": "TEST_ONLY",
    }


def deliver(data):
    url = os.environ["SHIELD_MARTA_TEST_URL"]
    parts = urlsplit(url)
    if (
        parts.scheme != "https"
        or not parts.hostname
        or parts.username is not None
        or parts.query
        or parts.fragment
        or data["environment"] not in ("test", "staging")
    ):
        raise ValueError("Test HTTPS required")
    with requests.Session() as client:
        client.trust_env = False
        with client.post(
            url,
            json=data,
            timeout=(2, 4),
            allow_redirects=False,
            stream=True,
            cert=(os.environ["SHIELD_CERT"], os.environ["SHIELD_KEY"]),
            verify=os.environ["SHIELD_CA"],
            headers={"Idempotency-Key": data["event_id"]},
        ) as response:
            if response.status_code not in (200, 201, 202, 204):
                raise OSError("Unacknowledged")


def dispatch(cur, transport=deliver):
    if not flag("MARTA_ENABLED"):
        return False
    cur.execute("""SELECT e.*,o.attempts FROM shield_outbox o JOIN shield_events e ON e.id=o.event_id
        WHERE NOT o.dead AND o.sent IS NULL AND due<=now() ORDER BY due LIMIT 1 FOR UPDATE OF o SKIP LOCKED""")
    event = cur.fetchone()
    if not event:
        return False
    try:
        transport(payload(event))
    except (OSError, ValueError, KeyError, requests.RequestException):
        cur.execute(
            """UPDATE shield_outbox SET attempts=attempts+1,dead=attempts>=5,
            due=now()+%s*interval '1 second' WHERE event_id=%s""",
            (30 * 2 ** event["attempts"], event["id"]),
        )
        return False
    cur.execute("UPDATE shield_outbox SET sent=now() WHERE event_id=%s", (event["id"],))
    return True
