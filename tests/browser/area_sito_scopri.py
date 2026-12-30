"""Marketing e Biglietti accesi: due pagine di esempio portano li'."""
from datetime import datetime, timedelta, timezone

MIGRAZIONI = ("business_cards_pilot", "business_cards_team", "marketing")
VARIABILI = {
    "QRFACILE_MARKETING": "1",
    "QRFACILE_MARKETING_START": (datetime.now(timezone.utc) - timedelta(days=1)).isoformat(),
    "QRFACILE_VCARD_PILOT": "1",
    "QRFACILE_VCARD_CUSTOMERS": "1",
}
