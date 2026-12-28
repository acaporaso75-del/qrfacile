"""Particolari dell'area amministrazione: registro AI e destinatario inventato delle fatture (finto SMTP)."""
FATTURE = "fatture@example.test"
MIGRAZIONI = ("ai_system_registry",)
VARIABILI = {"QRFACILE_INVOICE_TO": FATTURE}
