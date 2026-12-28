"""Avviatore delle aree g4_ai: prima quello di comuni2, con le sue protezioni, poi due sole sostituzioni.

- la scelta degli stili restituisce sempre gli stessi tre: nessun modello AI e nessuna chiamata esterna;
- i QR di prova usano l'indirizzo locale delle prove al posto di quello privato dello staging.
"""
import os
from pathlib import Path

_comune = Path(__file__).resolve().parents[1] / "avvio_comuni2" / "sitecustomize.py"
exec(compile(_comune.read_text(encoding="utf-8"), str(_comune), "exec"))

_piani_comuni, _grafica_comune = _CAMBI["qrfacile_app.module_plans"], _CAMBI["qrfacile_app.ai_design"]  # noqa: F821


def _piani_g4(modulo):
    _piani_comuni(modulo)
    modulo.private_origin = lambda: os.environ["APP_BASE_URL"]


def _grafica_g4(modulo):
    _grafica_comune(modulo)
    modulo.suggest = lambda _descrizione: list(modulo.STYLES)[:3]


_CAMBI.update({"qrfacile_app.module_plans": _piani_g4, "qrfacile_app.ai_design": _grafica_g4})  # noqa: F821
