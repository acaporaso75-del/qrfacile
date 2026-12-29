"""Pagina pubblica e anteprima del vino aperte da chi e' gia' entrato: lingue ed etichetta non ancora pubblicata."""
from __future__ import annotations

import pytest
from aiuti_etichette import prepara  # noqa: F401 - prepara e' una fixture
from ambiente import BASE, VINO
from area_g7_ruoli_b_comuni import (  # noqa: F401 - al_lavoro e' una fixture
    COLLEGATI, INTERNI, LINGUE, al_lavoro, ancora_entrato, selettore_lingua, stesso_vino_in,
)
from playwright.sync_api import expect

pytestmark = pytest.mark.area("g7_ruoli_b_pagina_pubblica")
ACCEDI = "Accedi per completare o vedere l’anteprima"


@pytest.mark.parametrize("ruolo", COLLEGATI)
def prova_g7_lingue_della_pagina_pubblica(nav, db, al_lavoro, ruolo):  # noqa: F811
    dati, page = al_lavoro(ruolo, "pubblicato"), nav.page
    indirizzo = f"/e/{dati['slug']}"
    page.goto(indirizzo)
    for sigla, lingua, parola in LINGUE:
        with nav.controllo("/e/…", sigla, f"stesso vino in {lingua}", ruolo):
            selettore_lingua(page, sigla).click()
            expect(page).to_have_url(f"{BASE}{indirizzo}?lang={lingua}")
            stesso_vino_in(page, lingua, parola, VINO)
    ancora_entrato(nav, db, dati["account"])


@pytest.mark.parametrize("ruolo", INTERNI)
def prova_g7_lingue_dell_anteprima(nav, al_lavoro, ruolo):  # noqa: F811
    dati, page = al_lavoro(ruolo, "completo"), nav.page
    indirizzo = f"/app/wine/{dati['w']}/preview"
    page.goto(indirizzo)
    for sigla, lingua, parola in LINGUE:
        with nav.controllo("/app/wine/…/preview", sigla, f"stesso vino in {lingua}", ruolo):
            selettore_lingua(page, sigla).click()
            expect(page).to_have_url(f"{BASE}{indirizzo}?lang={lingua}")
            stesso_vino_in(page, lingua, parola, VINO)


@pytest.mark.parametrize("ruolo", ["cantina", "business"])
def prova_g7_etichetta_non_pubblicata(nav, db, al_lavoro, ruolo):  # noqa: F811
    """La cantina arriva subito all'anteprima; l'azienda, che con quel vino non c'entra, non vede nessun dato."""
    dati, page = al_lavoro(ruolo, "bozza"), nav.page
    if ruolo == "business":
        nav.ammetti("403")
    page.goto(f"/e/{dati['slug']}")
    expect(page.get_by_text("Etichetta non ancora pubblicata", exact=True)).to_be_visible()
    atteso = "si apre l'anteprima di questo vino" if ruolo == "cantina" else "accesso rifiutato, senza dati del vino"
    with nav.controllo("/e/…", ACCEDI, f"{atteso}, senza rifare l'accesso", ruolo):
        page.get_by_role("link", name=ACCEDI).click()
        expect(page).to_have_url(f"{BASE}/preview/{dati['slug']}")
        if ruolo == "cantina":
            expect(page.get_by_text(VINO).first).to_be_visible()
        else:
            expect(page.get_by_role("heading", name="Accesso non consentito")).to_be_visible()
            expect(page.get_by_text(VINO)).to_have_count(0)
    ancora_entrato(nav, db, dati["account"])
