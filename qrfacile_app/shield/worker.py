"""Run once per minute via systemd. The database is the durable job queue."""

import os

from ..db import pg
from . import flag, mode
from .events import dispatch, emit
from .files import health
from .urls import recheck


def heartbeat(cur, name, state, detail):
    cur.execute("SELECT state FROM shield_health WHERE component=%s", (name,))
    before = cur.fetchone()
    if state == "OK" and before and before["state"] != "OK":
        emit(cur, "SECURITY_RECOVERED", name, "RECOVERED")
    cur.execute(
        """INSERT INTO shield_health(component,state,detail) VALUES(%s,%s,%s)
        ON CONFLICT(component) DO UPDATE SET state=excluded.state,detail=excluded.detail,ts=now()""",
        (name, state, detail),
    )


def tick():
    if mode() == "DISABLED":
        return
    with pg() as conn:
        cur = conn.cursor()
        cur.execute(
            "SELECT pg_try_advisory_xact_lock(hashtext('shield.tick')) AS acquired"
        )
        if not cur.fetchone()["acquired"]:
            return
        try:
            if not flag("CLAMAV_ENABLED"):
                raise OSError("OFF")
            heartbeat(cur, "ClamAV", "OK", health())
        except (ValueError, OSError) as exc:
            code = (
                "SIGNATURES_OUTDATED"
                if str(exc) == "SIGNATURES_OUTDATED"
                else "CLAMAV_OFFLINE"
            )
            heartbeat(cur, "ClamAV", "ERROR", code)
            emit(cur, code, "UNAVAILABLE", "HELD")
        cur.execute("DELETE FROM shield_rate WHERE ts<now()-interval '1 day'")
        cur.execute("""UPDATE shield_scans SET state='REVIEW_REQUIRED' WHERE state IN ('PENDING','SCANNING')
                       AND ts<now()-interval '15 minutes'""")
        cur.execute(
            "SELECT count(*) AS n FROM shield_scans WHERE state IN ('PENDING','SCANNING','ERROR','REVIEW_REQUIRED')"
        )
        if cur.fetchone()["n"] >= 50:
            emit(cur, "SCAN_QUEUE_OVERLOAD", "QUEUE_LIMIT", "REVIEW")
        days = max(int(os.getenv("SHIELD_RETENTION_DAYS", "30")), 1)
        cur.execute(
            """DELETE FROM shield_scans WHERE state IN ('CLEAN','REJECTED')
                    AND ts<now()-%s*interval '1 day'""",
            (days,),
        )
        cur.execute(
            """DELETE FROM shield_checks WHERE ts<now()-%s*interval '1 day'
            AND state IN ('VERIFIED','LOW_RISK')""",
            (days,),
        )
        cur.execute("""SELECT q.id FROM qr_items q JOIN LATERAL
            (SELECT max(ts) AS latest FROM shield_checks WHERE qr=q.id AND tenant=q.owner_user_id
             AND operation IN ('RECHECK','PUBLISH','EDIT','RESTORE')) c ON TRUE
            WHERE q.qr_type='external' AND q.status='attiva' AND c.latest<now()-interval '1 hour'
            ORDER BY c.latest LIMIT 100 FOR UPDATE OF q SKIP LOCKED""")
        for row in cur.fetchall():
            recheck(cur, row["id"])
    for _ in range(25):
        with pg() as conn:
            if not dispatch(conn.cursor()):
                break


if __name__ == "__main__":
    tick()
