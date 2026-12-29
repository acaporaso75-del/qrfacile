"""Crediti, Centro Moduli, biglietti ed etichetta in inglese: i testi si leggono interi a 390 e 1280 px."""
from __future__ import annotations

import re

import pytest
from aiuti_etichette import entra, prepara  # noqa: F401 - prepara e' una fixture
from area_g8_vista_altre import CONTRASTO, RIGHE, misura_vista, riquadri, si_toccano
from biglietti_comuni import crea_biglietto
from playwright.sync_api import expect

pytestmark = pytest.mark.area("g8_vista_altre")


def prova_g8_pacchetti_leggibili(nav, cantina):
    page, telefono = nav.page, misura_vista(nav)
    entra(nav, cantina)
    with nav.controllo("/app/billing", "pacchetti", "etichetta «Consigliato» sopra il nome e al massimo tre colonne"):
        page.goto("/app/billing")
        scheda = page.locator(".billingPack").filter(has=page.locator(".billingPackBadge"))
        expect(scheda).to_have_count(1)
        (etichetta,), (nome,) = riquadri(scheda.locator(".billingPackBadge")), riquadri(scheda.locator(".billingPackName"))
        assert not si_toccano(etichetta, nome) and etichetta["b"] <= nome["y"], (etichetta, nome)
        colonne = {round(r["x"]) for r in riquadri(page.locator(".billingPack"))}
        assert len(colonne) == (1 if telefono else 3), colonne


def prova_g8_movimenti_leggibili(nav, cantina):
    page, telefono = nav.page, misura_vista(nav)
    entra(nav, cantina)
    with nav.controllo("/app/billing", "Movimenti crediti", "ogni movimento si legge intero senza scorrere di lato"):
        page.goto("/app/billing")
        tabella = page.get_by_role("region", name="Movimenti dei crediti")
        assert tabella.evaluate("e => e.scrollWidth - e.clientWidth") <= 0
        celle = tabella.locator("tbody td")
        expect(celle).to_have_count(5)
        for cella in celle.all():
            expect(cella).to_be_visible()
        titoli = celle.evaluate_all("es => es.map(e => getComputedStyle(e, '::before').content.replaceAll('\"', ''))")
        assert titoli == (["Tipo", "Variazione", "Motivo", "Riferimento", "Data"] if telefono else ["none"] * 5)


def prova_g8_moduli_in_arrivo(nav, cantina):
    page = nav.page
    misura_vista(nav)
    entra(nav, cantina)
    with nav.controllo("/app/start", "In arrivo", "i testi hanno contrasto di almeno 4,5 e le schede restano spente"):
        page.goto("/app/start")
        spenti = page.locator("#in-arrivo + .start-grid button.start-tile")
        expect(spenti).not_to_have_count(0)
        for spento in spenti.all():
            expect(spento).to_be_disabled()
            for testo in (spento.locator(".h2"), spento.locator(".p")):
                assert testo.evaluate(CONTRASTO) >= 4.5, testo.inner_text()


def prova_g8_biglietti(nav, db, cantina):
    page = nav.page
    misura_vista(nav)
    entra(nav, cantina)
    vuoto = page.get_by_text("Non hai ancora biglietti.")
    with nav.controllo("/app/business-cards", "Nuovo biglietto", "l'elenco vuoto lo dice e il pulsante apre la scheda"):
        page.goto("/app/business-cards")
        expect(vuoto).to_be_visible()
        page.get_by_role("link", name="Nuovo biglietto", exact=True).click()
        expect(page).to_have_url(re.compile("/app/business-cards/new$"))
    slug = crea_biglietto(db, cantina)
    with nav.controllo("/app/business-cards", "elenco", "con un biglietto la frase sparisce"):
        page.goto("/app/business-cards")
        expect(page.get_by_role("link", name="Gestisci", exact=True)).to_be_visible()
        expect(vuoto).to_have_count(0)
    with nav.controllo("/c/…", "Divisioni", "nessun nome di divisione si spezza a meta' parola", "visitatore"):
        page.goto(f"/c/{slug}")
        voci = page.locator(".division a, .division p")
        expect(voci).not_to_have_count(0)
        for voce in voci.all():
            assert voce.evaluate(RIGHE) == 1, voce.inner_text()


def prova_g8_didascalie_in_inglese(nav, prepara):  # noqa: F811
    page, dati = nav.page, prepara("pubblicato")
    misura_vista(nav)
    page.goto(f"/e/{dati['slug']}")
    expect(page.locator("figcaption").first).to_have_text("Fronte etichetta")
    with nav.controllo("/e/…", "EN", "la didascalia della foto e' in inglese", "visitatore"):
        page.locator(".languageSwitch").get_by_role("link", name="EN", exact=True).click()
        expect(page.locator("html")).to_have_attribute("lang", "en")
        expect(page.locator("figcaption").first).to_have_text("Front label")
        expect(page.get_by_text("Fronte etichetta")).to_have_count(0)
