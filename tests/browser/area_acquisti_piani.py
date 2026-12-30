"""Impostazioni dell'area acquisti_piani: finto PayPal locale e piani accesi."""
from finto_paypal import avvia

VARIABILI = {**avvia().variabili(), "PROVE_PIANI": "1", "QRFACILE_PASS_CHECKOUT": "1"}
