"""Controllo finale: ogni riga, con e senza spiegazione, porta al campo che corregge quel dato; corretto il dato, la riga sparisce."""
from __future__ import annotations

import pytest
from aiuti_etichette import DATI, arrivo, prepara, testo_pagina  # noqa: F401 - prepara e' una fixture
from area_g7_ruoli_b_comuni import DEL_VINO, al_lavoro  # noqa: F401 - al_lavoro e' una fixture
from playwright.sync_api import expect

pytestmark = pytest.mark.area("g8_revisione")
CONTROLLO, COMPILA = "/app/wine/…/review", "/app/wine/…/compliance"
INGREDIENTE, ALLERGENE, CODICE = "#f-ingredient-name", "#f-allergen-name", "input[name=rec_bottle_code]"
# riga senza spiegazione: (sezione, campo che scrive quel dato)
MAI_SCRITTI = {
    "Ingredienti": ("ingredienti", INGREDIENTE), "Allergeni": ("ingredienti", ALLERGENE),
    "Energia kJ": ("nutrizione", "#nutrition-energy-kj"), "Energia kcal": ("nutrizione", "#nutrition-energy-kcal"),
    "Grassi": ("nutrizione", "#nutrition-fat"), "Acidi grassi saturi": ("nutrizione", "#nutrition-saturates"),
    "Carboidrati": ("nutrizione", "#nutrition-carbs"), "Zuccheri": ("nutrizione", "#nutrition-sugars"),
    "Proteine": ("nutrizione", "#nutrition-protein"), "Sale": ("nutrizione", "#nutrition-salt"),
    "Imballaggi": ("riciclabilita", CODICE),
}


def righe(page):
    return page.locator("main .card ul li > a")


def testi(page):
    return [" ".join(r.inner_text().split()) for r in righe(page).all()]


def si_corregge(page, w, sezione, campo):
    expect(page).to_have_url(arrivo(f"/app/wine/{w}/compliance#{sezione}"))
    expect(testo_pagina(page)).to_contain_text(DATI)
    expect(page.locator(f"#{sezione}")).to_be_visible()
    expect(page.locator(campo)).to_be_visible()
    expect(page.locator(campo)).to_be_editable()


@pytest.mark.parametrize("ruolo", DEL_VINO)
def prova_g8_ogni_dato_mai_scritto(nav, al_lavoro, ruolo):  # noqa: F811
    dati, page = al_lavoro(ruolo, "bozza"), nav.page
    revisione = f"/app/wine/{dati['w']}/review"
    page.goto(revisione)
    assert sorted(testi(page)) == sorted(MAI_SCRITTI)
    for elemento, (sezione, campo) in MAI_SCRITTI.items():
        with nav.controllo(CONTROLLO, elemento, f"si apre la sezione {sezione} con il campo di quel dato", ruolo):
            page.goto(revisione)
            page.locator("main .card ul li").get_by_role("link", name=elemento, exact=True).click()
            si_corregge(page, dati["w"], sezione, campo)


@pytest.mark.parametrize("ruolo", DEL_VINO)
def prova_g8_corretto_il_dato_la_riga_sparisce(nav, db, al_lavoro, ruolo):  # noqa: F811
    """Le due forme insieme: gli allergeni mai scritti e il codice dell'imballaggio, che ha la spiegazione."""
    dati, page = al_lavoro(ruolo, "completo"), nav.page
    w = dati["w"]
    revisione = f"/app/wine/{w}/review"
    db.execute("DELETE FROM wine_allergens WHERE wine_id=%s", (w,))
    db.execute("UPDATE wine_recycle_items SET code=NULL WHERE wine_id=%s", (w,))
    page.goto(revisione)
    prime = testi(page)
    assert len(prime) == 2 and prime[0] == "Allergeni" and prime[1].startswith("Codici ambientali incompleti — "), prime
    with nav.controllo(CONTROLLO, "Allergeni", "si scrive l'allergene e la riga non c'è più", ruolo):
        righe(page).nth(0).click()
        si_corregge(page, w, "ingredienti", ALLERGENE)
        page.get_by_role("textbox", name="Aggiungi allergene").fill("Solfiti")
        page.get_by_role("button", name="Aggiungi allergene").click()
        expect(page.locator(".complianceChip", has_text="Solfiti")).to_be_visible()
        page.goto(revisione)
        assert testi(page) == prime[1:]
    with nav.controllo(CONTROLLO, prime[1], "si scrive il codice e il controllo non trova più nulla", ruolo):
        righe(page).nth(0).click()
        si_corregge(page, w, "riciclabilita", CODICE)
        page.locator(CODICE).fill("GL 71")
        page.get_by_role("button", name="Salva", exact=True).click()
        expect(page.get_by_text("Dati salvati correttamente")).to_be_visible()
        page.goto(revisione)
        expect(page.get_by_text("Tutti i dati obbligatori sono presenti").first).to_be_visible()
        expect(righe(page)).to_have_count(0)


@pytest.mark.parametrize("ruolo", DEL_VINO)
def prova_g8_allergeni_da_verificare(nav, db, al_lavoro, ruolo):  # noqa: F811
    """La riga con la spiegazione che nessuna prova premeva: solfiti segnati sul lotto, nessun allergene in elenco."""
    dati, page = al_lavoro(ruolo, "completo"), nav.page
    db.execute("DELETE FROM wine_allergens WHERE wine_id=%s", (dati["w"],))
    db.execute("UPDATE qr_wines SET contains_sulfites=TRUE WHERE id=%s", (dati["w"],))
    page.goto(f"/app/wine/{dati['w']}/review")
    trovate = testi(page)
    assert len(trovate) == 1 and trovate[0].startswith("Allergeni non dichiarati — "), trovate
    with nav.controllo(CONTROLLO, trovate[0], "si apre la sezione con il campo degli allergeni", ruolo):
        righe(page).first.click()
        si_corregge(page, dati["w"], "ingredienti", ALLERGENE)
