"""Area cantina_moduli: tutti i moduli, i piani e le grafiche AI accesi; PayPal finto e locale."""
from pathlib import Path

from area_sito_scopri import MIGRAZIONI  # noqa: F401 - tabelle di Marketing e Biglietti
from area_sito_scopri import VARIABILI as MODULI
from finto_paypal import avvia

VARIABILI = {**avvia().variabili(), **MODULI, "PROVE_PIANI": "1", "QRFACILE_PASS_CHECKOUT": "1",
             "PYTHONPATH": str(Path(__file__).resolve().parent / "avvio_di_cantina")}
