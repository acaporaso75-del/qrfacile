"""Home e guida con la stampa GS1 accesa, premute da chi e' gia' entrato."""
from __future__ import annotations

import prova_sito_retro
import pytest
from ambiente import BASE
from area_g5_ruoli_sito import arrivi_da_collegato, chi, controllo_da_collegato, copia, nav  # noqa: F401 - fixture comprese
from playwright.sync_api import expect
from prova_sito_retro import RETRO, app  # noqa: F401 - avvia l'app con la stampa GS1

pytestmark = pytest.mark.area("g5_ruoli_sito_retro")
FORMATI = "Apri Formati ed EAN"


@pytest.mark.parametrize("pagina", ["/", "/guide", f"{RETRO}?bevanda=liquori"])
def prova_collegamenti(nav, chi, pagina):  # noqa: F811
    """Ogni collegamento, uno per uno. «Apri Formati ed EAN» si apre solo alla cantina: per gli altri vale la prova qui sotto."""
    voci = arrivi_da_collegato(prova_sito_retro.VOCI[pagina])
    if FORMATI in voci and chi != "cantina":
        voci[FORMATI] = "pdf"  # il valore che la prova del visitatore salta
    copia(prova_sito_retro.prova_collegamenti, VOCI={pagina: voci},
          controlla_contenuto=controllo_da_collegato(prova_sito_retro.controlla_contenuto))(nav, pagina)


# Dove finisce «Apri Formati ed EAN» per chi non ha una cantina sua: nessuno di loro vede i formati.
SENZA_FORMATI = {"studio": "/app/new-wine", "collaboratore": "/app/new-wine", "admin": "/app/new-wine", "business": "/app/wine-formats"}


@pytest.mark.parametrize("chi", SENZA_FORMATI, indirect=True)
def prova_formati_non_raggiunti(nav, chi):  # noqa: F811
    """Il clic sta fuori dal controllo: cosi' la matrice non segna la voce come provata per un ruolo che non arriva ai formati."""
    page = nav.page
    if chi == "business":
        nav.ammetti("403")
    page.goto("/guide")
    page.get_by_role("link", name=FORMATI, exact=True).click()
    with nav.controllo("/guide", FORMATI, f"{chi}: finisce su {SENZA_FORMATI[chi]} senza vedere i formati", "visitatore"):
        expect(page).to_have_url(BASE + SENZA_FORMATI[chi])
        expect(page.get_by_role("heading", name="Formati ed EAN", exact=True)).to_have_count(0)
        if chi == "business":
            expect(page.get_by_role("heading", level=1)).to_have_text("Accesso non consentito")
        assert nav.collegato()
