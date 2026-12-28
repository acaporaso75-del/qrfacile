"""Local decisions only. Disabled until explicitly configured."""

import hashlib
import os


def flag(key):
    return os.getenv("SHIELD_" + key) == "1"


def mode():
    if not flag("ENABLED"):
        return "DISABLED"
    value = os.getenv("SHIELD_ENFORCEMENT_MODE", "ENFORCE")
    if value not in ("DISABLED", "MONITOR", "ENFORCE"):
        raise ValueError("Invalid Shield mode")
    return value


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()
