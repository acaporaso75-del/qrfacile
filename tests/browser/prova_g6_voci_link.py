"""QR Link e quiz: ritorno alla bozza, segnalazione e risposte di prova, per ogni ruolo che li usa.

Mini-pagina e galleria hanno gli stessi testi ma pagine scritte in due file diversi (minipage.py e page.py). Per questo nel
controllo della segnalazione si salva anche il contenuto: il pulsante premuto prima dice di quale dei due si tratta.
"""
from __future__ import annotations

import pytest
from ambiente import BASE, SITO_FINTO
from moduli2_comuni import RUOLI, entrato
from playwright.sync_api import expect
from prova_link import accetta, modulo_link, pubblica_link  # noqa: F401 - accende il modulo
from prova_link_pagine import nuovo
from prova_moduli_comuni import nuova_bozza
from strumenti_moduli import accendi, compila, larghezza_in_piu, riga

pytestmark = pytest.mark.area("g6_voci_link")
# tipo: etichetta, campi, anteprima, pagina dell'anteprima come la annota il registro, un pezzo che ha solo quel file
CONTENUTI = {
    "minipage": ("Mini-pagina", {"minipage_title": "Bar Centrale", "minipage_text": "Aperti tutti i giorni"},
                 "Anteprima della mini-pagina", "/preview", "/app/link/…/preview", ".card > .buttons"),
    "gallery": ("Galleria foto e video", {"gallery_title": "La sala", "gallery_video_1": f"{SITO_FINTO}/sala"},
                "Anteprima della galleria", "/preview/gallery", "/app/link/…/preview/…", ".card > .grid"),
}


@pytest.fixture(scope="session", autouse=True)
def quiz_acceso(dsn):
    accendi(dsn, "quiz")


@pytest.mark.parametrize("tipo", CONTENUTI)
@pytest.mark.parametrize("ruolo", RUOLI)
def prova_bozza_e_segnalazione(nav, db, ruolo, tipo):
    page = nav.page
    etichetta, campi, anteprima, coda, pagina, pezzo = CONTENUTI[tipo]
    (campo, titolo), *_ = campi.items()
    entrato(nav, db, ruolo)
    if ruolo != "admin":  # l'amministratore non deve accettare le condizioni
        accetta(page)
    numero = nuovo(page, tipo)
    scheda = f"{BASE}/app/link/{numero}"
    compila(page, campi)
    salva = page.get_by_role("button", name=f"Usa {etichetta} e salva", exact=True)
    salva.click()
    expect(page.get_by_text("Contenuto salvato")).to_be_visible()
    with nav.contesto.expect_page() as attesa:
        page.get_by_role("link", name=anteprima, exact=True).click()
    bozza = attesa.value
    expect(bozza).to_have_url(scheda + coda)
    expect(bozza.get_by_role("heading", level=1)).to_have_text(titolo)
    expect(bozza.locator(pezzo)).to_have_count(1)
    expect(bozza.get_by_text("Segnala contenuto")).to_have_count(0)
    with nav.controllo(pagina, "Torna alla bozza", f"{etichetta}: si torna alla scheda di quel QR, ancora in bozza", ruolo):
        bozza.locator("main > footer").get_by_role("link", name="Torna alla bozza", exact=True).click()
        expect(bozza).to_have_url(scheda)
        expect(bozza.locator(f'[name="{campo}"]')).to_have_value(titolo)
        assert riga(db, numero)["status"] == "bozza"
    assert nav.clic[-1]["pagina"] == pagina
    bozza.close()
    pubblica_link(page)
    slug = riga(db, numero)["slug"]
    chi_apre = [(nav.contesto.new_page(), ruolo)]
    if ruolo == "cantina":
        chi_apre.append((nav.nuovo_contesto().new_page(), "visitatore"))
    for aperta, chi in chi_apre:
        with nav.controllo("/d/…", "Segnala contenuto", f"{etichetta}: si apre la segnalazione di quel QR", chi):
            salva.click()
            expect(page.get_by_text("Contenuto salvato")).to_be_visible()
            aperta.goto(f"/d/{slug}")
            expect(aperta.get_by_role("heading", level=1)).to_have_text(titolo)
            expect(aperta.locator(pezzo)).to_have_count(1)
            expect(aperta.get_by_text("Torna alla bozza")).to_have_count(0)
            assert larghezza_in_piu(nav, aperta) == 0
            aperta.locator("main > footer").get_by_role("link", name="Segnala contenuto", exact=True).click()
            expect(aperta).to_have_url(f"{BASE}/segnala/{slug}")
            expect(aperta.get_by_role("heading", level=1)).to_have_text("Segnala un contenuto")
            expect(aperta.get_by_text(slug)).to_be_visible()
        assert [c["pulsante"] for c in nav.clic[-2:]] == [f"Usa {etichetta} e salva", "Segnala contenuto"]


@pytest.mark.parametrize("ruolo", RUOLI)
def prova_quiz_di_prova(nav, db, ruolo):
    page = nav.page
    entrato(nav, db, ruolo)
    numero = nuova_bozza(page, "quiz", "Riciclo")
    prima = riga(db, numero)
    page.get_by_role("link", name="Prova il quiz", exact=True).click()
    expect(page).to_have_url(f"{BASE}/app/quiz/{numero}/preview")
    for scelta, esito in (("1", "Risultato: 1 su 1"), ("2", "Risultato: 0 su 1")):
        with nav.controllo("/app/quiz/…/preview", "Verifica le risposte", f"risposta {scelta}: {esito}, il quiz resta com'era", ruolo):
            page.goto(f"/app/quiz/{numero}/preview")
            page.locator(f"#quiz-answer-1-{scelta}").check()
            page.get_by_role("button", name="Verifica le risposte", exact=True).click()
            expect(page.get_by_role("heading", level=1)).to_have_text(esito)
            expect(page.get_by_text("Risultato di prova. Nessuna risposta è stata salvata.")).to_be_visible()
            assert riga(db, numero) == prima
        assert nav.clic[-1]["destinazione"] == "POST /app/quiz/…/preview"
        assert larghezza_in_piu(nav, page) == 0
