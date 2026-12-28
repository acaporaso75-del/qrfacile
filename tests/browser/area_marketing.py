"""Area Marketing: tabelle e variabili che servono solo qui."""
from datetime import datetime, timedelta, timezone

MIGRAZIONI = ("marketing",)
VARIABILI = {
    "QRFACILE_MARKETING": "1",
    "QRFACILE_MARKETING_START": (datetime.now(timezone.utc) - timedelta(days=5)).isoformat(timespec="seconds"),
}
