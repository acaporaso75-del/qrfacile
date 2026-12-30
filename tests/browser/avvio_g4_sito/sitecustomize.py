"""Avviatore delle sole aree g4_galleria e g4_comuni, nella CI: Python lo carica da solo se e' in PYTHONPATH.

La galleria della home e il testo completo dell'acquisto QR Link si vedono solo in staging o in produzione.
Qui le due pagine li mostrano anche nelle prove, e nient'altro cambia: APP_ENV resta "test", PayPal resta "sandbox",
il modello AI non serve e nessuna richiesta esce. Si rifiuta di partire fuori dal database locale delle prove.
"""
import os
import sys
from urllib.parse import urlsplit

_base = urlsplit(os.environ.get("DATABASE_URL", ""))
if os.environ.get("APP_ENV") != "test" or _base.hostname != "127.0.0.1" or not _base.path.startswith("/qrfacile_test_"):
    sys.exit("Avviatore di prova usato fuori dalle prove")


class _Ambiente:
    """Il modulo os visto da una sola pagina, con una sola variabile diversa."""

    def __init__(self, nome, valore):
        self._cambio = (nome, valore)

    def getenv(self, nome, altrimenti=None):
        return self._cambio[1] if nome == self._cambio[0] else os.getenv(nome, altrimenti)

    def __getattr__(self, nome):
        return getattr(os, nome)


def _home(modulo):
    modulo.os = _Ambiente("APP_ENV", "staging")


def _grafica(modulo):
    modulo.enabled = lambda: True
    modulo.suggest = lambda _descrizione: list(modulo.STYLES)[:3]


def _condizioni(modulo):
    modulo.os = _Ambiente("PAYPAL_MODE", "live")


_CAMBI = {}
if os.environ.get("PROVE_G4_GALLERIA") == "1":
    _CAMBI |= {"qrfacile_app.landing_routes": _home, "qrfacile_app.ai_design": _grafica}
if os.environ.get("PROVE_G4_CONDIZIONI") == "1":
    _CAMBI |= {"qrfacile_app.checkout_ui": _condizioni}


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
