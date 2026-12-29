"""Pagina dei visitatori già attiva: con un dato che manca, avviso e stato vanno insieme nelle due lingue. 390 px e desktop."""
from __future__ import annotations

import pytest
from aiuti_etichette import prepara  # noqa: F401 - prepara e' una fixture
from area_g7_ruoli_b_comuni import LINGUE, al_lavoro, selettore_lingua  # noqa: F401 - al_lavoro e' una fixture
from playwright.sync_api import expect

pytestmark = pytest.mark.area("g13_pagina")
DIFETTI = {
    "senza sale": ("ALTER TABLE wine_nutrition ALTER salt DROP NOT NULL", "UPDATE wine_nutrition SET salt=NULL WHERE wine_id=%s"),
    "ingredienti di soli spazi": ("INSERT INTO ingredients_master(name) VALUES ('  ') ON CONFLICT DO NOTHING",
                                  "UPDATE wine_meta SET extra_ingredients=' ' WHERE wine_id=%s",
                                  "DELETE FROM wine_ingredients WHERE wine_id=%s",
                                  "INSERT INTO wine_ingredients(wine_id,ingredient_id) SELECT %s,id FROM ingredients_master WHERE name='  '"),
}
PAROLE = {"it": ("Pagina attiva", "In completamento", "Informazioni in aggiornamento"),
          "en": ("Active page", "In completion", "Information being updated")}


@pytest.mark.parametrize("difetto", DIFETTI)
def prova_g13_avviso_e_stato_insieme(nav, db, al_lavoro, difetto):  # noqa: F811
    dati, page = al_lavoro("cantina", "pubblicato"), nav.page
    stato, avviso = page.locator(".statusBadge"), page.locator(".continuityNotice")
    page.goto(f"/e/{dati['slug']}")
    expect(stato).to_have_text(PAROLE["it"][0])
    expect(avviso).to_have_count(0)
    for istruzione in DIFETTI[difetto]:
        db.execute(istruzione, (dati["w"],) if "%s" in istruzione else None)
    for sigla, lingua, _ in LINGUE:
        _, in_completamento, titolo = PAROLE[lingua]
        with nav.controllo("/e/…", sigla, f"{difetto}: avviso e stato vanno insieme ({lingua})", "cantina"):
            selettore_lingua(page, sigla).click()
            expect(stato).to_have_text(in_completamento)
            expect(avviso).to_contain_text(titolo)
            expect(avviso).to_be_visible()
            assert page.locator("html").evaluate("e => e.scrollWidth <= e.clientWidth")
