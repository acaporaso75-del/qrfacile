"""Biglietti, prova SmartCard, grafica AI e piani come li vede un cliente. Nessun pagamento parte: PayPal resta "sandbox" e senza chiavi."""
from pathlib import Path

from area_sito_accesi import MIGRAZIONI as DEL_SITO_ACCESO
from area_sito_accesi import VARIABILI as DEL_SITO

MIGRAZIONI = (*DEL_SITO_ACCESO, "ai_system_registry")  # pagine dell'amministratore
VARIABILI = {**DEL_SITO, "PYTHONPATH": str(Path(__file__).resolve().parent / "avvio_g5_link_spento"),
             "PROVE_PIANI": "produzione", "PROVE_GRAFICA": "1", "QRFACILE_AI_BINDINGS": "1"}
