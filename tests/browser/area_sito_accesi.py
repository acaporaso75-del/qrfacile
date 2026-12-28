"""Sito con Marketing, Biglietti e la prova SmartCard accesi."""
from area_sito_scopri import MIGRAZIONI as DI_SCOPRI
from area_sito_scopri import VARIABILI as DI_SCOPRI_VARIABILI

MIGRAZIONI = (*DI_SCOPRI, "smartcard_trials")
VARIABILI = {**DI_SCOPRI_VARIABILI, "QRFACILE_SMARTCARD_TRIAL": "1"}
