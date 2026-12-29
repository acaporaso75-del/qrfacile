"""Shield acceso solo in questo ambiente finto, per leggerne le date: le etichette del vino restano fuori."""
from area_admin_shield import MIGRAZIONI  # noqa: F401 - le legge ambiente.py

VARIABILI = {"SHIELD_ENABLED": "1", "SHIELD_ENFORCEMENT_MODE": "ENFORCE"}
