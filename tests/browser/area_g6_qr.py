"""Aiuti delle prove g6 sull'indirizzo dei QR Link: avvio dell'app con un altro indirizzo pubblico e domini di prova."""
from __future__ import annotations

import re
import subprocess
from contextlib import contextmanager

import pytest
from ambiente import PORTA, PORTA_SITO, SITO_FINTO
from playwright.sync_api import sync_playwright


@contextmanager
def avvio_con(indirizzo: str):
    """Le variabili di base non si cambiano dall'area: solo qui l'app parte con questo APP_BASE_URL."""
    avviati = []

    class Avvio(subprocess.Popen):
        def __init__(self, comando, *resto, **opzioni):
            if isinstance(comando, list) and any(str(v).startswith("APP_BASE_URL=") for v in comando):
                comando = [f"APP_BASE_URL={indirizzo}" if str(v).startswith("APP_BASE_URL=") else v for v in comando]
                avviati.append(comando)
            super().__init__(comando, *resto, **opzioni)

    with pytest.MonkeyPatch.context() as cambio:
        cambio.setattr(subprocess, "Popen", Avvio)
        yield avviati


@contextmanager
def browser_con(sito: str):
    """Come il browser di base; in piu' ``sito`` porta all'app avviata qui. Nessun altro nome si raggiunge."""
    nomi = {sito: PORTA, SITO_FINTO: PORTA_SITO}
    regole = ", ".join([*(f"MAP {s.removeprefix('http://')} 127.0.0.1:{p}" for s, p in nomi.items()), "MAP * ~NOTFOUND", "EXCLUDE 127.0.0.1"])
    with sync_playwright() as p:
        browser = p.chromium.launch(args=[f"--host-resolver-rules={regole}"])
        yield browser
        browser.close()


def ammetti_sito(nav, sito: str) -> None:
    nav.contesto.route(re.compile("^" + re.escape(sito) + "/"), lambda r: r.continue_())
