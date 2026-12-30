"""Grafica AI, Marketing e Biglietti accesi insieme: servono le pagine da cui la grafica si apre e si riprende."""
from pathlib import Path

import area_biglietti
import area_marketing

MIGRAZIONI = (*area_biglietti.MIGRAZIONI, *area_marketing.MIGRAZIONI)
VARIABILI = {
    **area_biglietti.VARIABILI, **area_marketing.VARIABILI,
    "PYTHONPATH": str(Path(__file__).resolve().parent / "avvio_comuni2"), "PROVE_PIANI": "anteprima",
    "PROVE_GRAFICA": "1", "QRFACILE_AI_BINDINGS": "1",
}
