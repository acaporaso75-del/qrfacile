"""Provvisoria: la prova di carico del verificatore, con i reinvii, a 35 secondi invece di 15. Tolta dopo la misura."""
import time
from types import SimpleNamespace

import pytest
import test_g9_verifica_stalli as verifica
from test_g4_accesso_vino_nuovo import mondo  # noqa: F401 - mondo e' una fixture condivisa

pytestmark = pytest.mark.integration


def test_the_other_operations_for_longer(mondo, monkeypatch, capsys):  # noqa: F811
    prima = []

    def monotonic():
        if not prima:  # la prima lettura fissa la fine della prova
            prima.append(True)
            return time.monotonic() + 20
        return time.monotonic()

    monkeypatch.setattr(verifica, "time", SimpleNamespace(monotonic=monotonic, sleep=time.sleep))
    inizio = time.monotonic()
    verifica.test_the_other_operations_together(mondo, monkeypatch, capsys)
    assert time.monotonic() - inizio >= 34
