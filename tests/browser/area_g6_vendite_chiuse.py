"""Come g5_link_spento, ma senza gli avvisi di pagamento: tutte le vendite online risultano chiuse."""
from pathlib import Path

import area_g5_link_spento

MIGRAZIONI = area_g5_link_spento.MIGRAZIONI
VARIABILI = {**area_g5_link_spento.VARIABILI,
             "PYTHONPATH": str(Path(__file__).resolve().parent / "avvio_g6_vendite_chiuse")}
