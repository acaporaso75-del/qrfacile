"""Impostazioni dell'area biglietti: modulo acceso anche per i clienti, con un dominio pubblico inventato."""
MIGRAZIONI = ("business_cards_pilot", "business_cards_team")
VARIABILI = {
    "QRFACILE_VCARD_PILOT": "1",
    "QRFACILE_VCARD_CUSTOMERS": "1",
    "QRFACILE_VCARD_BASE_URL": "https://biglietti.example.test",
}
