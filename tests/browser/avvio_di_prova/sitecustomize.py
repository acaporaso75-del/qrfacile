"""Avviatore di prova: Python lo carica da solo quando questa cartella e' in PYTHONPATH.

Serve soltanto all'app avviata da ``ambiente.py`` nella CI, mai a quella in produzione:
- porta il nome dell'API sandbox di PayPal sul finto server locale;
- con PROVE_PIANI=1 riconosce l'ambiente di prova come quello dei piani, che altrimenti
  accettano solo il nome del database di staging o di produzione.
Si rifiuta di partire se l'app non sta usando il database locale delle prove.
"""
import os
import socket
import sys
from urllib.parse import urlsplit

_base = urlsplit(os.environ.get("DATABASE_URL", ""))
if os.environ.get("APP_ENV") != "test" or _base.hostname != "127.0.0.1" or not _base.path.startswith("/qrfacile_test_"):
    sys.exit("Avviatore di prova usato fuori dalle prove")

_risolvi = socket.getaddrinfo


def _getaddrinfo(host, port, *args, **kwargs):
    if host == "api-m.sandbox.paypal.com":
        host, port = "127.0.0.1", int(os.environ["PROVE_PAYPAL_PORTA"])
    return _risolvi(host, port, *args, **kwargs)


socket.getaddrinfo = _getaddrinfo


class _Piani:
    """Dopo il caricamento di module_plans sostituisce i due controlli sull'ambiente, e nient'altro."""

    def find_spec(self, nome, percorso=None, bersaglio=None):
        if nome != "qrfacile_app.module_plans":
            return None
        from importlib.util import find_spec

        sys.meta_path.remove(self)
        spec = find_spec(nome)
        carica = spec.loader.exec_module

        def exec_module(modulo):
            carica(modulo)
            modulo.preview = lambda: True
            modulo.serialize = _serialize

        spec.loader.exec_module = exec_module
        return spec


def _serialize(cur, uid):
    """Lo stesso blocco e lo stesso orologio dell'app, senza il confronto del nome del database."""
    cur.execute("SELECT pg_advisory_xact_lock(hashtext('module-pass'), %s)", (uid,))
    cur.execute("SELECT clock_timestamp() AS ts")
    return cur.fetchone()["ts"]


if os.environ.get("PROVE_PIANI") == "1":
    sys.meta_path.insert(0, _Piani())
