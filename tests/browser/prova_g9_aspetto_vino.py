"""Pagine del vino mai fotografate: ogni passo dei dati, riquadri aperti, piano, storico, sessione scaduta."""
from __future__ import annotations

import re

import pytest
from aiuti_cantina import chiudi_sessioni, sessione_scaduta
from aiuti_etichette import Errori, entra, prepara  # noqa: F401 - prepara e' una fixture
from area_g9_aspetto_scatti import foto
from passi_comuni2 import da_lavoro, persona, tabella_commissioni
from playwright.sync_api import expect

pytestmark = pytest.mark.area("g9_aspetto_vino")
RUOLO = "cantina"
APERTE = {
    "scheda": "/app/wine/{w}", "export": "/app/wine/{w}/export", "immagini": "/app/wine/{w}/images", "report": "/app/wine/{w}/compliance-report",
    "piano": "/app/wine/{w}/compliance-advisor", "accessi": "/app/wine/{w}/access-center", "etichetta-accessi": "/app/label/{l}/acl",
    "etichetta-storia": "/app/label/{l}/history", "etichetta-dati": "/app/label/{l}/compliance", "etichetta-immagine": "/app/label/{l}/image",
    "tipografia": "/app/print/send?slug={slug}", "tipografia-inviata": "/app/print/send?slug={slug}&sent=1", "tipografia-senza-qr": "/app/print/send",
    "copia-lotti": "/app/bulk/clone", "cruscotto": "/app/dashboard", "cruscotto-completo": "/app/dashboard?view=full",
    "anteprima": "/preview/{slug}", "nuovo-lotto": "/app/new-wine", "impostazioni": "/app/winery/settings",
}


@pytest.fixture(scope="session", autouse=True)
def commissioni(dsn):
    tabella_commissioni(dsn)


@pytest.mark.parametrize("stato", ["bozza", "completo"])
def prova_g9_dati_a_ogni_passo(nav, cantina, prepara, stato):  # noqa: F811
    dati = prepara(stato)
    entra(nav, cantina)
    with Errori() as errori:
        for passo in ("ingredienti", "nutrizione", "riciclabilita"):
            foto(nav, errori, RUOLO, f"dati-{passo}-{stato}", f"/app/wine/{dati['w']}/compliance#{passo}", aperti=True)


@pytest.mark.parametrize("stato", ["bozza", "pubblicato"])
def prova_g9_riquadri_aperti(nav, cantina, prepara, stato):  # noqa: F811
    dati = prepara(stato)
    entra(nav, cantina)
    with Errori() as errori:
        for nome, indirizzo in APERTE.items():
            foto(nav, errori, RUOLO, f"{nome}-{stato}-aperto", indirizzo.format(**dati), aperti=True)


def prova_g9_storico_delle_verifiche(nav, cantina, prepara):  # noqa: F811
    page, dati = nav.page, prepara("completo")
    entra(nav, cantina)
    with Errori() as errori:
        foto(nav, errori, RUOLO, "storico-vuoto", f"/app/wine/{dati['w']}/compliance-replays")
        for _ in range(2):
            page.get_by_role("button", name="Salva verifica corrente nello storico").click()
            expect(page.get_by_role("link", name="Apri dettaglio").first).to_be_visible()
        foto(nav, errori, RUOLO, "storico", f"/app/wine/{dati['w']}/compliance-replays", aperti=True)
        page.get_by_role("link", name="Apri dettaglio").first.click()
        foto(nav, errori, RUOLO, "storico-dettaglio", aperti=True)


@pytest.mark.parametrize("ruolo", ["studio", "collaboratore"])
def prova_g9_chi_lavora_per_la_cantina(nav, db, cantina, prepara, ruolo):  # noqa: F811
    dati, account = prepara("pubblicato"), persona(db, ruolo)
    da_lavoro(db, account, cantina, dati["l"])
    entra(nav, account)
    with Errori() as errori:
        for nome, indirizzo in {"area": "/studio", "scheda": "/app/wine/{w}", "nuovo-lotto": "/app/new-wine", "etichetta": "/app/label/{l}",
                                "dati": "/app/wine/{w}/compliance#nutrizione", "report": "/app/wine/{w}/compliance-report"}.items():
            foto(nav, errori, ruolo, f"{nome}-aperto", indirizzo.format(**dati), aperti=True)


def prova_g9_sessione_scaduta_davvero(nav, db, cantina, prepara):  # noqa: F811
    page, dati = nav.page, prepara("bozza")
    entra(nav, cantina)
    page.goto(f"/app/wine/{dati['w']}/review")
    chiudi_sessioni(db, cantina)
    with Errori() as errori:
        page.goto(f"/app/wine/{dati['w']}/images")
        expect(page).to_have_url(re.compile("/login"))
        sessione_scaduta(page)
        foto(nav, errori, "visitatore", "sessione-scaduta")
