"""Home con la galleria degli otto moduli e le grafiche AI di esempio, come in produzione."""
from pathlib import Path

from area_sito_scopri import MIGRAZIONI  # noqa: F401 - la legge ambiente.py
from area_sito_scopri import VARIABILI as DI_SCOPRI

VARIABILI = {**DI_SCOPRI, "PYTHONPATH": str(Path(__file__).resolve().parent / "avvio_g4_sito"),
             "PROVE_G4_GALLERIA": "1", "QRFACILE_SHOWCASE": "1"}
