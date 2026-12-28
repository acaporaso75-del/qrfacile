"""Grafiche AI con stili finti, Marketing e Biglietti: servono le pagine a cui la grafica si applica."""
import area_biglietti
import area_marketing
from area_g4_ai import VARIABILI as COMUNI

MIGRAZIONI = (*area_biglietti.MIGRAZIONI, *area_marketing.MIGRAZIONI)
VARIABILI = {**area_biglietti.VARIABILI, **area_marketing.VARIABILI, **COMUNI}
