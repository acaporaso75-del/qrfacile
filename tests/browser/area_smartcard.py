"""Biglietti piu' la prova gratuita di SmartCard Social. Le vendite restano spente."""
import area_biglietti

MIGRAZIONI = (*area_biglietti.MIGRAZIONI, "smartcard_trials")
VARIABILI = {**area_biglietti.VARIABILI, "QRFACILE_SMARTCARD_TRIAL": "1"}
