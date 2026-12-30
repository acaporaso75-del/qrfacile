"""SmartCard con le vendite accese, solo in modalita' di prova e con il finto PayPal locale."""
import area_acquisti_piani
import area_smartcard

MIGRAZIONI = area_smartcard.MIGRAZIONI
VARIABILI = {**area_smartcard.VARIABILI, **area_acquisti_piani.VARIABILI, "QRFACILE_SMARTCARD_SALES": "1"}
