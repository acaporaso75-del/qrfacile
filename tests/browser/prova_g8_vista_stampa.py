"""Stampa in cantina: moduli con titolo, pulsanti staccati dai campi e, se manca l'EAN, che cosa fare."""
from __future__ import annotations

import re

import pytest
from aiuti_etichette import entra, prepara  # noqa: F401 - prepara e' una fixture
from area_g8_vista_altre import misura_vista, riquadri
from playwright.sync_api import expect
from prova_stampa_gs1 import app, lotto  # noqa: F401 - app con la stampa GS1 accesa e lotto con l'EAN

pytestmark = pytest.mark.area("g8_vista_stampa")


def prova_g8_moduli_di_stampa(nav, cantina, lotto):  # noqa: F811
    page = nav.page
    misura_vista(nav)
    entra(nav, cantina)
    with nav.controllo("/app/wine/…/stampa", "moduli", "ogni modulo ha un titolo e nessun pulsante tocca campi o altri pulsanti"):
        page.goto(lotto["stampa"])
        for titolo, pulsante in (("Stampa", "Anteprima e stampa"), ("Salva queste misure", "Salva profilo"),
                                 ("Controlla prima di stampare", "Controlla QR ed EAN")):
            modulo = page.locator("form", has=page.get_by_role("heading", name=titolo, exact=True))
            expect(modulo.get_by_role("button", name=pulsante, exact=True)).to_be_visible()
        for modulo in page.locator("main form", has=page.locator("select, input:not([type=hidden])")).all():
            pulsanti = riquadri(modulo.locator("button"))
            fondo = max(r["b"] for r in riquadri(modulo.locator("select, input:not([type=hidden])")))
            assert min(r["y"] for r in pulsanti) - fondo >= 8, (fondo, pulsanti)
            for uno, altro in zip(pulsanti, pulsanti[1:]):
                assert altro["y"] - uno["b"] >= 6 or altro["x"] - uno["d"] >= 6, (uno, altro)
        moduli = riquadri(page.locator("main form.card"))
        assert all(sotto["y"] - sopra["b"] >= 8 for sopra, sotto in zip(moduli, moduli[1:])), moduli


def prova_g8_senza_ean_si_sa_dove_andare(nav, cantina, prepara):  # noqa: F811
    dati, page = prepara("pubblicato"), nav.page
    misura_vista(nav)
    entra(nav, cantina)
    nav.ammetti("409")
    with nav.controllo("/app/wine/…/stampa", "Apri Formati ed EAN", "la pagina dice che manca l'EAN e porta ai formati"):
        assert page.goto(f"/app/wine/{dati['w']}/stampa").status == 409
        expect(page.locator("main")).to_contain_text("Questo lotto non ha un codice a barre (EAN)")
        page.get_by_role("link", name="Apri Formati ed EAN", exact=True).click()
        expect(page).to_have_url(re.compile(rf"/app/wine-formats\?winery_id={cantina['cantina_id']}$"))
        expect(page.get_by_role("heading", name="Formati ed EAN")).to_be_visible()
