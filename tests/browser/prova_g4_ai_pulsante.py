"""Grafiche AI: il pulsante scritto dal cliente nella pagina di prova apre sito, WhatsApp, telefono o posta."""
from __future__ import annotations

import pytest
from ambiente import BASE
from grafica_comuni2 import scegli_grafica, tabelle_della_grafica
from passi_admin_studio import entra
from passi_comuni2 import RUOLI, persona
from playwright.sync_api import expect
from strumenti_moduli import compila, siti_finti

pytestmark = pytest.mark.area("g4_ai_pulsante")
SCELTA, SALVA = "/app/ai/link/prova", "Salva e prova la pagina →"
SITO = "https://sito.example.test/catalogo"


@pytest.fixture(scope="session", autouse=True)
def tabelle(dsn):
    tabelle_della_grafica(dsn)


@pytest.fixture(params=RUOLI)
def account(request, nav, db):
    chi = persona(db, request.param)
    entra(nav, chi)
    return chi


PULSANTI = (
    ("site", "Vedi il sito", SITO, SITO),
    ("wa", "Scrivici", "+39 333 0000001", "https://wa.me/393330000001"),
    ("call", "Chiamaci", "+39 0825 000001", "tel:+390825000001"),
    ("mail", "Mandaci una email", "info@bottega.example.test", "mailto:info@bottega.example.test"),
)


@pytest.mark.parametrize("tipo, testo, scritto, destinazione", PULSANTI, ids=[p[0] for p in PULSANTI])
def prova_pulsante_della_pagina(nav, db, account, tipo, testo, scritto, destinazione):
    """Il pulsante scritto dal cliente apre davvero sito, WhatsApp, telefono o posta."""
    page, elemento = nav.page, f"{testo} ↗"
    siti_finti(nav.contesto, "sito.example.test", "wa.me")
    scegli_grafica(db, account, "link")
    page.goto(f"{SCELTA}?choice=0")
    compila(page, {"kind": tipo, "label": testo, "target": scritto})
    page.get_by_role("button", name=SALVA, exact=True).click()
    expect(page).to_have_url(BASE + SCELTA)
    with nav.controllo(SCELTA, elemento, f"apre {destinazione}", account["ruolo"]):
        pulsante = page.get_by_role("link", name=elemento, exact=True)
        if destinazione.startswith("https:"):
            pulsante.click()
            expect(page).to_have_url(destinazione)
            expect(page).to_have_title("Sito finto")
        else:
            # Il browser delle prove non ha telefono e posta: segnala l'indirizzo esatto che ha provato ad aprire.
            nav.ammetti(f"richiesta esterna non riuscita: {destinazione}")
            with page.expect_event("requestfailed", lambda r: r.url == destinazione):
                pulsante.click()
            expect(page).to_have_url(BASE + SCELTA)
