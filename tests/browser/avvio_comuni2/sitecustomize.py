"""Avviatore delle sole aree comuni2_piani, comuni2_grafica e comuni2_attiva, nella CI.

Piani e grafica AI riconoscono solo staging e produzione. Qui si sostituisce soltanto quel riconoscimento:
nessun pagamento, nessun modello AI e nessuna uscita di rete. Si rifiuta di partire fuori dalle prove.
"""
import os
import sys
from urllib.parse import urlsplit

_base = urlsplit(os.environ.get("DATABASE_URL", ""))
if os.environ.get("APP_ENV") != "test" or _base.hostname != "127.0.0.1" or not _base.path.startswith("/qrfacile_test_"):
    sys.exit("Avviatore di prova usato fuori dalle prove")

_PAGINE_VERE = os.environ.get("PROVE_PIANI") == "produzione"


def _serialize(cur, uid):
    """Lo stesso blocco e lo stesso orologio dell'app, senza il confronto del nome del database."""
    cur.execute("SELECT pg_advisory_xact_lock(hashtext('module-pass'), %s)", (uid,))
    cur.execute("SELECT clock_timestamp() AS ts")
    return cur.fetchone()["ts"]


def _piani(modulo):
    modulo.production = lambda: _PAGINE_VERE
    modulo.preview = lambda: not _PAGINE_VERE
    modulo.serialize = _serialize


def _grafica(modulo):
    modulo.enabled = lambda: True


_CAMBI = {"qrfacile_app.module_plans": _piani}
if os.environ.get("PROVE_GRAFICA") == "1":
    _CAMBI["qrfacile_app.ai_design"] = _grafica


class _Sostituzioni:
    def find_spec(self, nome, percorso=None, bersaglio=None):
        cambia = _CAMBI.pop(nome, None)
        if cambia is None:
            return None
        from importlib.util import find_spec

        spec = find_spec(nome)
        carica = spec.loader.exec_module

        def exec_module(modulo):
            carica(modulo)
            cambia(modulo)

        spec.loader.exec_module = exec_module
        return spec


sys.meta_path.insert(0, _Sostituzioni())
