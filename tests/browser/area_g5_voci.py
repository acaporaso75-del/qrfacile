"""SmartCard in vendita e QR Link con i testi della vendita reale; paga sempre il finto PayPal locale."""
from pathlib import Path

import area_moduli2_vendite

MIGRAZIONI = area_moduli2_vendite.MIGRAZIONI
VARIABILI = {**area_moduli2_vendite.VARIABILI, "PROVE_G4_CONDIZIONI": "1",
             "PYTHONPATH": str(Path(__file__).resolve().parent / "avvio_g5_voci")}
