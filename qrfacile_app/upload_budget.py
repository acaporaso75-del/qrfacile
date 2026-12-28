"""Cross-worker rolling day buckets, private state on this single application host."""

import os
import shutil
import sqlite3
import time
from contextlib import closing
from pathlib import Path


def reserve(state, uid, size, daily_bytes, now):
    with closing(sqlite3.connect(state, timeout=3)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        db.execute(
            "CREATE TABLE IF NOT EXISTS uploads (uid INTEGER, ts INTEGER, bytes INTEGER)"
        )
        db.execute("CREATE INDEX IF NOT EXISTS uploads_ts ON uploads(ts)")
        db.execute("CREATE INDEX IF NOT EXISTS uploads_uid ON uploads(uid,ts)")
        db.execute("DELETE FROM uploads WHERE ts<=?", (now - 86400,))
        used, recent = db.execute(
            "SELECT COALESCE(SUM(bytes),0),COUNT(*) FILTER (WHERE ts>?) FROM uploads WHERE uid=?",
            (now - 60, uid),
        ).fetchone()
        if used + size > daily_bytes or recent >= 40:
            return False
        db.execute("INSERT INTO uploads VALUES(?,?,?)", (uid, now, size))
        return True


def account_budget(session, size):
    from .auth_core import _session_user_id
    from .services.storage import get_uploads_dir

    location = os.getenv("QRFACILE_UPLOAD_STATE")
    if not location:
        return
    root = get_uploads_dir().resolve()
    db = Path(location)
    if not db.is_absolute() or db.resolve().is_relative_to(root):
        raise OSError("private state required")
    if shutil.disk_usage(root).free < (1024 << 20) + size:
        raise OSError("storage reserve")
    uid = _session_user_id(session)
    if not uid:
        return 401
    try:
        cap = int(os.environ.get("QRFACILE_UPLOAD_DAILY_MIB", "250")) << 20
        if not reserve(db, uid, size, cap, int(time.time())):
            return 429
    except (sqlite3.Error, ValueError) as exc:
        raise OSError("quota unavailable") from exc
    return None
