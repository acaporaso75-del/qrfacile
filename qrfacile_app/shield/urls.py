"""Offline adjudication. There is deliberately no DNS or HTTP client here."""

import os
from ipaddress import ip_address
from urllib.parse import urljoin, urlsplit

from fastapi import HTTPException

from ..db import pg
from ..external_target import external_destination
from . import digest, flag, mode
from .events import emit


def normalize(value):
    if not isinstance(value, str) or len(value) > 2000:
        return None
    target = external_destination(value.replace(" ", "%20"))
    if not target:
        return None
    p = urlsplit(target)
    host = p.hostname.rstrip(".")
    try:
        ip_address(host)
        return None
    except ValueError:
        pass
    if p.port not in (None, 443 if p.scheme == "https" else 80):
        return None
    return p._replace(netloc=host, path=p.path or "/").geturl()


def local(cur, tenant, target):
    cur.execute(
        """SELECT decision,digest FROM shield_rules WHERE tenant IN (0,%s)
        AND digest IN (%s,%s) AND expires>now() ORDER BY decision, (digest=%s) DESC LIMIT 1""",
        (
            tenant,
            digest(target),
            digest("host:" + urlsplit(target).hostname),
            digest(target),
        ),
    )
    row = cur.fetchone()
    if row and row["decision"] == "BLOCKED":
        return "BLOCKED"
    if (
        not flag("URL_CHECK_ENABLED")
        or os.getenv("SHIELD_REPUTATION_PROVIDER", "local") != "local"
    ):
        return "DOWN"
    if row and row["digest"] == digest(target):
        return "VERIFIED"
    return "UNKNOWN"


def evaluate(value, provider, *, reports=0, changes=0, anomaly=False, redirects=()):
    target = normalize(value)
    seen = set()
    status, reason = "VERIFIED", "EXACT_APPROVAL"
    for location in (None, *redirects):
        if location is not None:
            try:
                target = normalize(urljoin(target, location))
            except ValueError:
                target = None
        if not target:
            return "BLOCKED", "INVALID_TARGET"
        if target in seen or len(seen) >= 5:
            return "HIGH_RISK", "REDIRECT_CHAIN"
        seen.add(target)
        verdict = provider(target)
        if verdict == "BLOCKED":
            return "BLOCKED", "CONFIRMED"
        host = urlsplit(target).hostname
        if verdict == "DOWN":
            status, reason = "UNKNOWN", "PROVIDER_DOWN"
        elif verdict not in ("VERIFIED", "LOW_RISK"):
            if (
                "xn--" in host
                or host in {"bit.ly", "t.co", "tinyurl.com", "is.gd"}
                or host.count(".") > 5
            ):
                return "SUSPICIOUS", "DOMAIN_REVIEW"
            status, reason = "REVIEW_REQUIRED", "NO_EVIDENCE"
        elif verdict == "LOW_RISK" and status == "VERIFIED":
            status, reason = "LOW_RISK", "LOCAL_FEED"
    if reports or anomaly or changes >= int(os.getenv("SHIELD_CHANGE_LIMIT", "5")):
        return "SUSPICIOUS", "REVIEW_SIGNALS"
    return status, reason


def enabled():
    return mode() != "DISABLED"


def rate(cur, user, org, operation):
    if not enabled():
        return True
    actor = int(user["id"])
    org = int(org or -actor)
    cur.execute(
        "SELECT pg_advisory_xact_lock(hashtext('shield-actor'),hashtext(%s))",
        (str(actor),),
    )
    cur.execute(
        "SELECT pg_advisory_xact_lock(hashtext('shield-org'),hashtext(%s))", (str(org),)
    )
    cur.execute(
        """SELECT count(*) FILTER(WHERE actor=%s) AS personal,count(*) FILTER(WHERE org=%s) AS team
        FROM shield_rate WHERE ts>now()-interval '1 minute'""",
        (actor, org),
    )
    counts = cur.fetchone()
    cur.execute(
        "INSERT INTO shield_rate(actor,org,operation) VALUES(%s,%s,%s)",
        (actor, org, operation),
    )
    cur.execute(
        "SELECT email_verified, to_jsonb(u)->>'created_at' AS created FROM users u WHERE id=%s",
        (actor,),
    )
    row = cur.fetchone()
    import time

    new = (
        not row
        or not str(row["created"]).isdigit()
        or int(row["created"]) > time.time() - 86400
    )
    if (
        not row
        or (not row["email_verified"] and user.get("role") != "admin")
        or counts["personal"] >= (5 if new else 20)
        or counts["team"] >= 50
    ):
        emit(cur, "ACCOUNT_ABUSE", "RATE_OR_EMAIL", "HELD", actor, actor=actor)
        return mode() == "MONITOR"
    return True


def check(
    cur, tenant, qr, actor, value, operation, kind="link", *, version=True, reports=0
):
    if not enabled():
        return True
    target = normalize(value)
    fingerprint = digest(target or "")
    cur.execute(
        """SELECT count(*) AS n FROM shield_checks WHERE tenant=%s AND qr=%s
        AND operation='EDIT' AND ts>now()-interval '10 minutes'""",
        (tenant, qr),
    )
    changes = cur.fetchone()["n"]
    state, reason = evaluate(
        value, lambda t: local(cur, tenant, t), changes=changes, reports=reports
    )
    cur.execute(
        """INSERT INTO shield_checks(tenant,qr,digest,state,reason,actor,operation)
        VALUES(%s,%s,%s,%s,%s,%s,%s)""",
        (tenant, qr, fingerprint, state, reason, actor, operation),
    )
    if state not in ("VERIFIED", "LOW_RISK"):
        event = {
            "PROVIDER_DOWN": "REPUTATION_SERVICE_DOWN",
            "CONFIRMED": "PHISHING_DETECTED",
        }.get(reason, "URL_SUSPICIOUS")
        emit(
            cur,
            event,
            reason,
            "HELD" if mode() == "ENFORCE" else "OBSERVED",
            tenant,
            qr,
            actor=actor,
        )
        if (
            reason == "CONFIRMED"
            and operation in ("RECHECK", "REPORT")
            and mode() == "ENFORCE"
        ):
            cur.execute(
                "UPDATE qr_items SET status='sospesa' WHERE id=%s AND owner_user_id=%s AND qr_type='external'",
                (qr, tenant),
            )
            emit(cur, "QR_BLOCKED", "CONFIRMED", "SUSPENDED", tenant, qr, actor=actor)
            emit(
                cur,
                "DOMAIN_REPUTATION_ALERT",
                "PUBLISHED_THREAT",
                "SUSPENDED",
                tenant,
                qr,
                actor=actor,
            )
        return mode() == "MONITOR"
    if qr and version and mode() == "ENFORCE":
        # A recheck cannot extend an expiring exception, even during an outage.
        cur.execute(
            """SELECT least(expires,now()+%s*interval '1 hour') AS deadline
               FROM shield_rules WHERE tenant IN (0,%s) AND digest=%s
               AND decision='VERIFIED' AND expires>now() ORDER BY expires LIMIT 1 FOR SHARE""",
            (int(os.getenv("SHIELD_VALID_HOURS", "24")), tenant, fingerprint),
        )
        approval = cur.fetchone()
        if not approval:
            return False
        if operation == "RECHECK":
            cur.execute(
                """UPDATE shield_versions SET valid_until=%s
               WHERE id=(SELECT id FROM shield_versions WHERE qr=%s AND tenant=%s ORDER BY id DESC LIMIT 1)
               AND digest=%s""",
                (approval["deadline"], qr, tenant, fingerprint),
            )
            return bool(cur.rowcount)
        cur.execute(
            """INSERT INTO shield_versions(tenant,qr,actor,target,digest,host_digest,reason,kind,valid_until)
         VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
            (
                tenant,
                qr,
                actor,
                "" if urlsplit(target).query or urlsplit(target).fragment else target,
                fingerprint,
                digest("host:" + urlsplit(target).hostname),
                operation,
                kind,
                approval["deadline"],
            ),
        )
    return True


def targets(data):
    if isinstance(data, dict):
        for v in data.values():
            yield from targets(v)
    elif isinstance(data, list):
        for v in data:
            yield from targets(v)
    elif isinstance(data, str) and data.strip().lower().startswith(
        ("http:", "https:", "//")
    ):
        yield data.strip()


def gate(cur, row, user, kind, content, operation):
    if not enabled():
        return True
    tenant = row["owner_user_id"]
    actor = user["id"]
    if not rate(cur, user, row.get("winery_id") or -int(tenant), operation):
        return False
    if kind in ("link", "review"):
        return check(cur, tenant, row["id"], actor, content.get("url"), operation, kind)
    return all(
        check(cur, tenant, row["id"], actor, url, operation, kind, version=False)
        for url in set(targets(content))
    )


def profile(tenant, actor, data, operation, org=None):
    if not enabled():
        return
    with pg() as db:
        cur = db.cursor()
        ok = rate(cur, {"id": actor}, org or -int(tenant), operation) and all(
            check(cur, tenant, None, actor, url, operation, version=False)
            for url in set(targets(data))
        )
    if not ok:
        raise HTTPException(409, "Contenuto in attesa di verifica Shield.")


def allowed(cur, qr, value):
    if mode() != "ENFORCE":
        return True
    target = normalize(value)
    if not target:
        return False
    cur.execute(
        """SELECT v.digest,v.valid_until>now() AS valid,
            EXISTS (SELECT 1 FROM shield_rules r WHERE r.tenant IN (0,q.owner_user_id)
                AND r.digest IN (%s,%s) AND r.decision='BLOCKED' AND r.expires>now()) AS blocked
        FROM qr_items q LEFT JOIN LATERAL
        (SELECT digest,valid_until FROM shield_versions WHERE qr=q.id AND tenant=q.owner_user_id
          ORDER BY id DESC LIMIT 1) v ON true WHERE q.id=%s""",
        (digest(target), digest("host:" + urlsplit(target).hostname), qr),
    )
    row = cur.fetchone()
    if not row or row["blocked"]:
        return False
    # Legacy rows keep existing routing until enrolled. Never fall back on a hash mismatch.
    return row["digest"] is None or (row["valid"] and row["digest"] == digest(target))


def restore(cur, qr, tenant, version, actor):
    cur.execute(
        """SELECT v.* FROM shield_versions v JOIN qr_items q ON q.id=v.qr AND q.owner_user_id=v.tenant
        WHERE v.id=%s AND v.qr=%s AND v.tenant=%s AND q.qr_type='external'
        AND v.kind='link' AND COALESCE(q.payload->>'type','link')='link' FOR UPDATE OF q""",
        (version, qr, tenant),
    )
    old = cur.fetchone()
    if not old or digest(old["target"]) != old["digest"] or mode() != "ENFORCE":
        return False
    if not check(cur, tenant, qr, actor, old["target"], "RESTORE"):
        return False
    cur.execute(
        """UPDATE qr_items SET payload=payload || jsonb_build_object('type','link','url',%s::text,
        'content',COALESCE(payload->'content','{}'::jsonb)||jsonb_build_object('link',jsonb_build_object('url',%s::text))),
        updated_at=extract(epoch from now())::bigint WHERE id=%s AND owner_user_id=%s""",
        (old["target"], old["target"], qr, tenant),
    )
    emit(
        cur,
        "SECURITY_RECOVERED",
        "RESTORE",
        "VERSION_RESTORED",
        tenant,
        qr,
        actor=actor,
    )
    return True


def recheck(cur, qr, reports=0):
    cur.execute(
        """SELECT id,owner_user_id,payload FROM qr_items WHERE id=%s AND qr_type='external'
        FOR UPDATE""",
        (qr,),
    )
    row = cur.fetchone()
    if not row:
        return False
    data = row["payload"] or {}
    kind = data.get("type", "link")
    if kind not in ("link", "review"):
        return False
    value = ((data.get("content") or {}).get(kind) or {}).get("url") or data.get("url")
    return check(
        cur,
        row["owner_user_id"],
        qr,
        0,
        value,
        "REPORT" if reports else "RECHECK",
        kind,
        reports=reports,
    )
