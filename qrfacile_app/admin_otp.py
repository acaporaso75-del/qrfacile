"""Second factor for locally provisioned admins on a single application host."""
import os
import re
import sqlite3
import stat
from contextlib import closing
from pathlib import Path

from passlib.totp import TOTP, TokenError


# RFC 4226, section 4 (R6): the shared secret must be at least 128 bits. In base32 that is 26 characters.
MIN_KEY_CHARS = 26


def enabled():
    return bool(os.environ.get("QRFACILE_ADMIN_OTP_DIR"))


def _totp(uid):
    secret = Path(os.environ["QRFACILE_ADMIN_OTP_DIR"]) / (str(int(uid)) + ".key")
    if secret.is_symlink() or secret.stat().st_mode & (stat.S_IWGRP | stat.S_IRWXO):
        raise PermissionError("Second factor key is not private")
    key = secret.read_text(encoding="ascii").strip()
    # As passlib reads it: no spaces, hyphens or padding, and 8 and 0 stand for B and O.
    meaningful = re.sub(r"[\s=-]", "", key).upper().translate(str.maketrans("80", "BO"))
    if len(meaningful) < MIN_KEY_CHARS or len(set(meaningful)) == 1:
        raise ValueError("Second factor key is empty or too weak")
    return TOTP(key)


def _state():
    state = Path(os.environ["QRFACILE_ADMIN_OTP_STATE"])
    if not state.is_absolute():
        raise ValueError("Second factor state needs an absolute path")
    return state


def ready(uid):
    """Whether any code could work for this admin. Only explains a refusal: it never grants access or uses a code."""
    try:
        _totp(uid)
        state = _state()
        if not os.access(state.parent, os.W_OK | os.X_OK):
            return False
        if not state.exists():
            return True
        with closing(sqlite3.connect(state, timeout=2)) as db:
            db.execute("SELECT count(*) FROM sqlite_master").fetchone()
        return os.access(state, os.W_OK)
    except (ValueError, KeyError, OSError, sqlite3.Error):
        return False


def accept(uid, code):
    if not isinstance(code, str) or not code.isascii() or not code.isdigit() or len(code) != 6:
        return False
    try:
        counter = _totp(uid).match(code, window=30).counter
        with closing(sqlite3.connect(_state(), timeout=2)) as db, db:
            db.execute("CREATE TABLE IF NOT EXISTS counters (uid INTEGER PRIMARY KEY, last INTEGER NOT NULL)")
            return db.execute(
                "INSERT INTO counters VALUES (?,?) ON CONFLICT(uid) DO UPDATE SET last=excluded.last "
                "WHERE excluded.last>counters.last", (int(uid), counter)
            ).rowcount == 1
    except (TokenError, ValueError, KeyError, OSError, sqlite3.Error):
        return False
