"""Dati presenti ma sbagliati: l'anteprima li nomina e lo storico salva lo stesso piano della pagina. 390 px e desktop."""
from __future__ import annotations

import json

import pytest
from aiuti_etichette import collegamento_a, prepara  # noqa: F401 - prepara e' una fixture
from area_g7_ruoli_b_comuni import al_lavoro  # noqa: F401 - al_lavoro e' una fixture
from playwright.sync_api import expect
from strumenti import scarica

pytestmark = pytest.mark.area("g11_dati")
TITOLO = "Dati obbligatori non ancora completi"
SBAGLIATI = "Risultano ancora da completare: valori nutrizionali da correggere, riciclabilità da correggere."


def senza_scorrere(pagina):
    pagina.wait_for_load_state()  # senza lo stile la larghezza non vale
    assert pagina.locator("html").evaluate("e => e.scrollWidth <= e.clientWidth")


def prova_g11_dati_sbagliati(nav, db, al_lavoro):  # noqa: F811
    dati, page = al_lavoro("cantina", "completo"), nav.page
    w = dati["w"]
    page.goto(f"/app/wine/{w}/review")
    anteprima = page.frame_locator("iframe")
    page.get_by_role("button", name="Mobile", exact=True).click()
    expect(anteprima.get_by_role("heading", level=1)).to_be_visible()
    expect(anteprima.get_by_text(TITOLO)).to_have_count(0)
    db.execute("UPDATE wine_nutrition SET fat=-1 WHERE wine_id=%s", (w,))
    db.execute("DELETE FROM wine_recycle_items WHERE wine_id=%s", (w,))
    db.execute("INSERT INTO wine_recycle_items(wine_id,component,product,code) VALUES (%s,'closure','Sughero','')", (w,))
    with nav.controllo("/app/wine/…/review", "Mobile", "l'anteprima nomina i dati sbagliati", "cantina"):
        page.reload()
        page.get_by_role("button", name="Mobile", exact=True).click()
        expect(anteprima.locator(".warningBox", has_text=TITOLO)).to_contain_text(SBAGLIATI)
    page.goto(f"/app/wine/{w}/preview")
    with nav.controllo("/app/wine/…/preview", "EN", "gli stessi dati, in inglese", "cantina"):
        page.locator(".languageSwitch").get_by_role("link", name="EN", exact=True).click()
        expect(page.locator(".warningBox", has_text="Mandatory data not yet complete")).to_contain_text(
            "nutrition values to correct, recyclability to correct")
        senza_scorrere(page)


def prova_g11_storico_come_il_piano(nav, al_lavoro):  # noqa: F811
    dati, page = al_lavoro("cantina", "bozza"), nav.page
    w = dati["w"]
    page.goto(f"/app/wine/{w}/compliance-advisor")
    da_correggere = page.locator(".caMetric", has_text="Da correggere").locator("b")
    expect(da_correggere).to_have_text("4")
    page.get_by_role("link", name="Storico verifiche", exact=True).click()
    with nav.controllo("/app/wine/…/compliance-replays", "Salva verifica corrente nello storico", "la copia salvata conta come il piano", "cantina"):
        page.get_by_role("button", name="Salva verifica corrente nello storico").click()
        expect(page.get_by_text("Verifica salvata nello storico")).to_be_visible()
        page.get_by_role("link", name="Apri dettaglio", exact=True).click()
        expect(page.get_by_text("Integrità: Integra")).to_be_visible()
        codice = page.url.rsplit("/", 1)[1]
        page.get_by_text("Dettagli tecnici", exact=True).click()
        _, contenuto = scarica(page, collegamento_a(page, "Esporta JSON", f"/api/compliance-replays/{codice}/download"))
        assert json.loads(contenuto)["snapshot"]["advisor"]["priority_counts"]["BLOCKING"] == 4
        senza_scorrere(page)
