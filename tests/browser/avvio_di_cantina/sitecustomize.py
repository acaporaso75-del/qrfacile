"""Avviatore dell'area cantina_moduli: prima quello comune, con le sue protezioni, poi due sole sostituzioni.

- le grafiche AI risultano accese e scelgono tre stili fissi: il modello vero non e' nel repository;
- la pagina dei piani si mostra come ai clienti, senza le scritte dello staging; PayPal resta quello finto.
L'avviatore comune ferma tutto se l'app non usa il database locale delle prove.
"""
import sys
from importlib.util import find_spec
from pathlib import Path

_comune = Path(__file__).resolve().parents[1] / "avvio_di_prova" / "sitecustomize.py"
exec(compile(_comune.read_text(encoding="utf-8"), str(_comune), "exec"))


class _Dopo:
    """Cambia un modulo dell'app appena e' stato caricato."""

    def __init__(self, modulo, cambia):
        self.modulo, self.cambia = modulo, cambia

    def find_spec(self, nome, percorso=None, bersaglio=None):
        if nome != self.modulo:
            return None
        sys.meta_path.remove(self)
        spec = find_spec(nome)
        carica = spec.loader.exec_module

        def exec_module(modulo):
            carica(modulo)
            self.cambia(modulo)

        spec.loader.exec_module = exec_module
        return spec


def _grafiche(modulo):
    modulo.enabled = lambda: True
    modulo.suggest = lambda _descrizione: list(modulo.STYLES)[:3]


def _piani(modulo):
    modulo.preview = lambda: False


sys.meta_path.insert(0, _Dopo("qrfacile_app.ai_design", _grafiche))
sys.meta_path.insert(0, _Dopo("qrfacile_app.module_plan_ui", _piani))
