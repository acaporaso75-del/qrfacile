"""Come g6_vendite_chiuse, e anche la pagina dei prezzi legge le impostazioni della vendita reale."""
from pathlib import Path

import area_g6_vendite_chiuse

MIGRAZIONI = area_g6_vendite_chiuse.MIGRAZIONI
VARIABILI = {**area_g6_vendite_chiuse.VARIABILI,
             "PYTHONPATH": str(Path(__file__).resolve().parent / "avvio_g7_prezzi_chiusi")}
