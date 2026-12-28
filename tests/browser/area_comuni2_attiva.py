"""Pagine della grafica AI come le vede un cliente, con la prova gratuita da attivare. PayPal resta spento."""
from pathlib import Path

VARIABILI = {"PYTHONPATH": str(Path(__file__).resolve().parent / "avvio_comuni2"), "PROVE_PIANI": "produzione",
             "PROVE_GRAFICA": "1", "QRFACILE_AI_BINDINGS": "1"}
