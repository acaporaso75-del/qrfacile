"""Particolari dell'area admin_shield: Shield acceso solo qui, con chiavi e secondo fattore inventati."""
import secrets
import tempfile
from pathlib import Path

MIGRAZIONI = ("shield_v1",)
CARTELLA_OTP = Path(tempfile.mkdtemp(prefix="prove-otp-"))
COLLEGAMENTO_MARTA = "/marta/prove"
VARIABILI = {
    "SHIELD_ENABLED": "1", "SHIELD_ENFORCEMENT_MODE": "ENFORCE", "SHIELD_WINE_ENABLED": "1",
    "SHIELD_WINE_KEY": secrets.token_urlsafe(48), "SHIELD_WORKLIST_PATH": COLLEGAMENTO_MARTA,
    "QRFACILE_ADMIN_OTP_DIR": str(CARTELLA_OTP), "QRFACILE_ADMIN_OTP_STATE": str(CARTELLA_OTP / "contatori"),
}
