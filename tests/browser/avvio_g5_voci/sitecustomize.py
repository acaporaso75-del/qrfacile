"""Avviatore della sola area g5_voci, nella CI: Python lo carica da solo se e' in PYTHONPATH.

Riusa i due avviatori gia' presenti: il finto PayPal locale (avvio_di_prova) e il testo completo dell'acquisto
QR Link (avvio_g4_sito). In piu' il riquadro SmartCard scrive il nome di PayPal come in vendita reale. Cambia solo
quella scritta: il pagamento resta sul finto PayPal locale. Fuori dal database delle prove i due avviatori si fermano.
"""
import sys
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path


def _avvia(cartella):
    nome = f"_{cartella}"
    spec = spec_from_file_location(nome, Path(__file__).resolve().parents[1] / cartella / "sitecustomize.py")
    sys.modules[nome] = modulo = module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


class _OsDelRiquadro:
    """Il modulo os visto da smartcard_sales: solo dentro panel() PAYPAL_MODE vale "live"."""

    def __init__(self, vero):
        self._vero = vero

    def getenv(self, nome, altrimenti=None):
        if nome == "PAYPAL_MODE" and sys._getframe(1).f_code.co_name == "panel":
            return "live"
        return self._vero.getenv(nome, altrimenti)

    def __getattr__(self, nome):
        return getattr(self._vero, nome)


def _scritta(modulo):
    modulo.os = _OsDelRiquadro(modulo.os)


_avvia("avvio_di_prova")
_avvia("avvio_g4_sito")._CAMBI["qrfacile_app.smartcard_sales"] = _scritta
