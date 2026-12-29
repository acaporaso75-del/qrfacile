"""Aspetto delle pagine della cantina, dal cruscotto vuoto alla stampa: schermate intere a 390 e 1280 px."""
from __future__ import annotations

import psycopg
import pytest
from aiuti_collaboratore import crea_lotto
from aiuti_etichette import Errori, collega, crea_etichetta, crea_vino, entra, prepara  # noqa: F401 - prepara e' una fixture
from area_g8_aspetto_scatti import scatta

pytestmark = pytest.mark.area("g8_aspetto_cantina")
RUOLO = "cantina"
VUOTE = {
    "cruscotto-vuoto": "/app/dashboard", "menu": "/app/start", "nuovo-vino": "/app/new-wine-master", "nuovo-lotto-senza-vini": "/app/new-wine",
    "nuova-etichetta-senza-lotti": "/app/new-label", "ricerca-vuota": "/app/labels/search", "inviti-vuoto": "/app/invitations",
    "crediti": "/app/billing", "dati-fatturazione": "/app/billing-profile", "impostazioni": "/app/winery/settings",
    "logo": "/app/winery/logo", "link-vuoto": "/app/link", "link-nuovo": "/app/link/new",
}
BOZZA = {
    "scheda-bozza": "/app/wine/{w}", "dati": "/app/wine/{w}/compliance", "immagini-vuote": "/app/wine/{w}/images",
    "controllo-incompleto": "/app/wine/{w}/review", "export-bozza": "/app/wine/{w}/export", "accessi": "/app/wine/{w}/access-center",
    "nuovo-lotto": "/app/new-wine", "nuova-etichetta": "/app/new-label",
}
ONLINE = {
    "cruscotto-con-vini": "/app/dashboard", "scheda-online": "/app/wine/{w}", "dati-completi": "/app/wine/{w}/compliance",
    "immagini": "/app/wine/{w}/images", "controllo": "/app/wine/{w}/review", "pubblicato": "/app/wine/{w}/complete",
    "export": "/app/wine/{w}/export", "etichetta": "/app/label/{l}", "ricerca": "/app/labels/search",
    "report": "/app/wine/{w}/compliance-report", "impostazioni-con-studio": "/app/winery/settings",
}


@pytest.fixture(scope="session", autouse=True)
def modulo_link(dsn):
    """Il modulo Link e' spento per default: qui si accende come farebbe l'amministratore."""
    with psycopg.connect(dsn, autocommit=True) as db:
        db.execute("UPDATE module_switches SET enabled=TRUE WHERE key='link'")


def giro(nav, pagine, dati):
    with Errori() as errori:
        for nome, indirizzo in pagine.items():
            scatta(nav, errori, RUOLO, nome, indirizzo.format(**dati))


def prova_g8_cantina_appena_nata(nav, cantina):
    entra(nav, cantina)
    giro(nav, VUOTE, {})


def prova_g8_vino_in_bozza(nav, cantina, prepara):  # noqa: F811
    dati = prepara("bozza")
    entra(nav, cantina)
    giro(nav, BOZZA, dati)


def prova_g8_vino_online(nav, db, cantina, nuovo_studio, prepara):  # noqa: F811
    dati = prepara("pubblicato")
    lungo = crea_lotto(db, cantina, "Aglianico del Taburno Riserva Vigna del Castello Vecchio", "L-2024-0099")
    crea_etichetta(db, cantina, lungo)
    crea_vino(db, cantina, "Fiano senza lotti")
    collega(db, cantina, nuovo_studio())
    entra(nav, cantina)
    giro(nav, ONLINE, dati)
