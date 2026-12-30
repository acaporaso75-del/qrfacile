"""La misura degli spazi di prova_g10_dati: giusta anche se la pagina scorre, rossa se lo spazio manca davvero."""
from __future__ import annotations

import pytest
from aiuti_etichette import prepara  # noqa: F401 - prepara e' una fixture
from area_g7_ruoli_b_comuni import al_lavoro  # noqa: F401 - al_lavoro e' una fixture
from playwright.sync_api import expect
from prova_g10_dati import distanza

pytestmark = pytest.mark.area("g11_distanza")
COPPIA = ("#qrf-score-widget", ".complianceHeroCardTitle")
# La pagina va avanti e indietro senza fermarsi, a passi di 7 px.
SCORRE = """() => { let passo = 0; setInterval(() => window.scrollBy({top: ++passo % 40 < 20 ? 7 : -7, behavior: 'instant'}), 5); }"""


def due_letture(page, sopra, sotto, scorre):
    """La misura di prima: due letture separate, qui con uno scorrimento in mezzo."""
    primo = page.locator(sopra).first.bounding_box()
    page.evaluate("y => window.scrollBy({top: y, behavior: 'instant'})", scorre)
    secondo = page.locator(sotto).first.bounding_box()
    return secondo["y"] - primo["y"] - primo["height"]


def prova_g11_la_misura_non_dipende_dallo_scorrimento(nav, al_lavoro):  # noqa: F811
    dati, page = al_lavoro("cantina", "bozza"), nav.page
    page.goto(f"/app/wine/{dati['w']}/compliance")
    expect(page.locator(".qrfScoreBig")).to_have_text("Mancano 4 dati obbligatori")
    ferma = distanza(page, *COPPIA)
    assert 10 <= ferma <= 40, ferma
    # Prima: lo spazio e' giusto, ma lo scorrimento fra le due letture lo fa sembrare troppo piccolo.
    sbagliata = due_letture(page, *COPPIA, scorre=round(ferma) - 5)
    assert abs(sbagliata - 5) < 1, (ferma, sbagliata)
    # Ora: con la pagina sempre in movimento la misura resta quella.
    page.evaluate(SCORRE)
    posizioni, misure = set(), []
    for _ in range(20):
        posizioni.add(page.evaluate("window.scrollY"))
        misure.append(distanza(page, *COPPIA))
    assert len(posizioni) > 3, f"la pagina non scorre: {posizioni}"
    assert all(abs(misura - ferma) < 0.5 for misura in misure), (ferma, misure)
    # Se lo spazio manca davvero, la misura nuova lo vede e resta sotto la soglia di 10 px.
    page.add_style_tag(content=f"{COPPIA[1]} {{ margin-top: 3px !important; }}")
    stretta = distanza(page, *COPPIA)
    assert abs(stretta - 3) < 0.5, stretta
