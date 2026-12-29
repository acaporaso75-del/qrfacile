"""Aspetto delle pagine di stampa e formati, che si vedono solo con la stampa GS1 accesa: schermate a 390 e 1280 px."""
from __future__ import annotations

import pytest
from aiuti_etichette import Errori, entra, prepara  # noqa: F401 - prepara e' una fixture
from area_g8_aspetto_scatti import scatta
from prova_sito_retro import app  # noqa: F401 - avvia l'app con la stampa GS1
from prova_stampa_gs1 import lotto  # noqa: F401 - lotto pubblicato con il suo EAN

pytestmark = pytest.mark.area("g8_aspetto_stampa")
PAGINE = {"formati": "/app/wine-formats", "stampa": "/app/wine/{w}/stampa", "retro-gs1": "/app/wine/{w}/retro",
          "export-gs1": "/app/wine/{w}/export", "scheda-gs1": "/app/wine/{w}"}


def prova_g8_stampa_e_formati(nav, cantina, lotto):  # noqa: F811
    entra(nav, cantina)
    with Errori() as errori:
        for nome, indirizzo in PAGINE.items():
            scatta(nav, errori, "cantina", nome, indirizzo.format(**lotto))


def prova_g8_senza_ean(nav, cantina, prepara):  # noqa: F811
    """Lotto pubblicato ma senza EAN: la stampa non si apre e la pagina spiega che cosa manca."""
    dati = prepara("pubblicato")
    entra(nav, cantina)
    nav.ammetti("409 (Conflict)")
    with Errori() as errori:
        scatta(nav, errori, "cantina", "stampa-senza-ean", f"/app/wine/{dati['w']}/stampa", stato=409)


def prova_g8_prova_la_retroetichetta(nav):
    with Errori() as errori:
        scatta(nav, errori, "visitatore", "prova-retro", "/guide/retroetichetta")
