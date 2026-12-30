"""Scheda del lotto (data italiana, due misure spiegate) e stampa con un codice a barre salvato sbagliato. 390 px e desktop."""
from __future__ import annotations

import re

import pytest
from aiuti_etichette import collegamento_a, entra, prepara, testo_pagina  # noqa: F401 - prepara e' una fixture
from ambiente import BASE
from playwright.sync_api import expect
from prova_stampa_gs1 import app, lotto  # noqa: F401 - app (con la stampa GS1 accesa) e lotto sono fixture

pytestmark = pytest.mark.area("g9_affidamento")
SCHEDA, STAMPA = "/app/wine/…", "/app/wine/…/stampa"


def prova_g9_codice_sbagliato_e_scheda(nav, db, cantina, lotto):  # noqa: F811
    page = nav.page
    giusto = "0" + lotto["ean"]
    sbagliato = giusto[:-1] + str((int(giusto[-1]) + 1) % 10)
    db.execute("UPDATE wine_gs1_lots SET gtin=%s WHERE wine_id=%s", (sbagliato, lotto["w"]))
    entra(nav, cantina)
    page.goto(f"/app/wine/{lotto['w']}")
    expect(page.get_by_text(re.compile(r"aggiornato il \d\d/\d\d/\d{4} alle \d\d:\d\d"))).to_be_visible()
    expect(page.get_by_text("Conta i passi del percorso: 7 di 7 fatti.")).to_be_visible()
    page.wait_for_load_state()  # senza lo stile la larghezza non vale
    assert page.evaluate("document.documentElement.scrollWidth <= document.documentElement.clientWidth")
    nav.ammetti("409")
    with nav.controllo(SCHEDA, "Stampa GS1", "codice salvato sbagliato: la pagina dice quale e che cosa fare", "cantina"):
        collegamento_a(page, "Stampa GS1", lotto["stampa"]).click()
        expect(testo_pagina(page)).to_contain_text(f"Il codice a barre salvato per questo lotto ({sbagliato}) non è valido")
        expect(page.get_by_role("button", name="PDF", exact=True)).to_have_count(0)
        page.wait_for_load_state()  # senza lo stile la larghezza non vale
        assert page.evaluate("document.documentElement.scrollWidth <= document.documentElement.clientWidth")
    with nav.controllo(STAMPA, "Torna al lotto", "si torna alla scheda", "cantina"):
        collegamento_a(page, "Torna al lotto", f"/app/wine/{lotto['w']}").click()
        expect(page).to_have_url(f"{BASE}/app/wine/{lotto['w']}")
    with nav.controllo(STAMPA, "Scrivi all’assistenza", "si apre l'Assistenza", "cantina"):
        page.goto(lotto["stampa"])
        collegamento_a(page, "Scrivi all’assistenza", "/support").click()
        expect(page).to_have_url(f"{BASE}/support")
