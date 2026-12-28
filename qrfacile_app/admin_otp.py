"""Second factor for locally provisioned admins on a single application host."""
import os
import sqlite3
import stat
from contextlib import closing
from pathlib import Path

from passlib.totp import TOTP, TokenError


def enabled():
    return bool(os.environ.get("QRFACILE_ADMIN_OTP_DIR"))


def accept(uid, code):
    if not isinstance(code, str) or not code.isascii() or not code.isdigit() or len(code) != 6:
        return False
    try:
        secret = Path(os.environ["QRFACILE_ADMIN_OTP_DIR"]) / (str(int(uid)) + ".key")
        if secret.is_symlink() or secret.stat().st_mode & (stat.S_IWGRP | stat.S_IRWXO):
            return False
        counter = TOTP(secret.read_text(encoding="ascii").strip()).match(code, window=30).counter
        state = Path(os.environ["QRFACILE_ADMIN_OTP_STATE"])
        if not state.is_absolute():
            return False
        with closing(sqlite3.connect(state, timeout=2)) as db, db:
            db.execute("CREATE TABLE IF NOT EXISTS counters (uid INTEGER PRIMARY KEY, last INTEGER NOT NULL)")
            return db.execute(
                "INSERT INTO counters VALUES (?,?) ON CONFLICT(uid) DO UPDATE SET last=excluded.last "
                "WHERE excluded.last>counters.last", (int(uid), counter)
            ).rowcount == 1
    except (TokenError, ValueError, KeyError, OSError, sqlite3.Error):
        return False
