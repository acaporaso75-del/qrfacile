"""Avviatore dell'area g5_link_spento: quello di g4_ai, con le sue protezioni, e la pagina dei piani come in vendita reale.

La pagina dei piani legge PAYPAL_MODE "live" e mostra gli stessi controlli del pagamento, mentre il pagamento
resta in "sandbox", senza chiavi e senza rete: le prove non premono mai «Paga».
"""
import os
from pathlib import Path

_comune = Path(__file__).resolve().parents[1] / "avvio_g4_ai" / "sitecustomize.py"
exec(compile(_comune.read_text(encoding="utf-8"), str(_comune), "exec"))


class _Vendita:
    """Il modulo os visto dalla sola pagina dei piani."""

    def getenv(self, nome, altrimenti=None):
        return "live" if nome == "PAYPAL_MODE" else os.getenv(nome, altrimenti)

    def __getattr__(self, nome):
        return getattr(os, nome)


def _pagina_dei_piani(modulo):
    modulo.os = _Vendita()


def _vendita_aperta(modulo):
    modulo.checkout_enabled = lambda _modo: True


def _avvisi_di_pagamento(modulo):
    modulo.PAYPAL_WEBHOOK_ID = "prova"


_CAMBI.update({"qrfacile_app.module_plan_ui": _pagina_dei_piani, "qrfacile_app.pass_checkout": _vendita_aperta,  # noqa: F821
               "qrfacile_app.paypal_ui": _avvisi_di_pagamento})
