"""Vino da completare: piano, anteprima, cruscotto e pagina immagini dicono tutto ciò che manca. 390 px e desktop."""
from __future__ import annotations

import re

import pytest
from aiuti_etichette import arrivo, prepara  # noqa: F401 - prepara e' una fixture
from area_g7_ruoli_b_comuni import al_lavoro  # noqa: F401 - al_lavoro e' una fixture
from playwright.sync_api import expect

pytestmark = pytest.mark.area("g10_dati")
VALORI = "energia kJ, energia kcal, grassi, acidi grassi saturi, carboidrati, zuccheri, proteine, sale"


def senza_scorrere(page):
    page.wait_for_load_state()  # senza lo stile la larghezza non vale
    assert page.evaluate("document.documentElement.scrollWidth <= document.documentElement.clientWidth")


def prova_g10_vino_vuoto(nav, db, al_lavoro):  # noqa: F811
    dati, page = al_lavoro("cantina", "bozza"), nav.page
    w = dati["w"]
    with nav.controllo("/app/wine/…", "Piano di correzione", "quattro dati da correggere, come nelle altre pagine", "cantina"):
        page.goto(f"/app/wine/{w}")
        page.locator(f'a[href="/app/wine/{w}/compliance-advisor"]:visible').first.click()
        expect(page.locator(".caMetric", has_text="Da correggere").locator("b")).to_have_text("4")
        expect(page.locator(".caPriority.blocking")).to_have_count(4)
        senza_scorrere(page)
    with nav.controllo("/app/wine/…/review", "Mobile", "nell'anteprima si leggono tutti i valori mancanti", "cantina"):
        page.goto(f"/app/wine/{w}/review")
        page.get_by_role("button", name="Mobile", exact=True).click()
        expect(page.frame_locator("iframe").locator(".warningBox", has_text="Dati obbligatori non ancora completi")).to_contain_text(
            f"ingredienti, allergeni, {VALORI}, riciclabilità")
    db.execute("UPDATE qr_wines SET wine_name='' WHERE id=%s", (w,))
    with nav.controllo("/app/dashboard", "Completa i dati obbligatori", "il cruscotto elenca anche la quinta voce", "cantina"):
        page.goto("/app/dashboard?view=full")
        expect(page.locator(f"#wine-{w}")).to_contain_text(
            "Manca: nome vino, ingredienti, allergeni, valori nutrizionali, riciclabilità")
        senza_scorrere(page)
        page.get_by_role("link", name="Completa i dati obbligatori", exact=True).first.click()
        expect(page).to_have_url(re.compile(f"/app/wine/{w}/compliance"))


def prova_g10_valori_negativi(nav, db, al_lavoro):  # noqa: F811
    dati, page = al_lavoro("cantina", "completo"), nav.page
    w = dati["w"]
    page.goto(f"/app/wine/{w}/images")
    passo = page.locator('.qrfWizardStep[href$="#nutrizione"]')
    expect(passo).to_have_class(re.compile("complete"))
    db.execute("UPDATE wine_nutrition SET fat=-1 WHERE wine_id=%s", (w,))
    with nav.controllo("/app/wine/…/images", "Valori nutrizionali", "con un valore negativo il passo resta da completare", "cantina"):
        page.reload()
        expect(passo).not_to_have_class(re.compile("complete"))
        expect(passo.locator("small")).to_have_text("Da completare")
        passo.click()
        expect(page).to_have_url(arrivo(f"/app/wine/{w}/compliance#nutrizione"))


def distanza(page, sopra, sotto):
    """Spazio in pixel fra il fondo del primo elemento e la cima del secondo, che gli sta sotto."""
    # Le due posizioni si leggono nello stesso istante: la pagina puo' scorrere ancora dopo un clic.
    spazio = page.locator(sopra).first.evaluate(
        """(primo, secondo) => primo.getClientRects().length && secondo.getClientRects().length
           ? secondo.getBoundingClientRect().top - primo.getBoundingClientRect().bottom : null""",
        page.locator(sotto).first.element_handle())
    assert spazio is not None, (sopra, sotto)
    return spazio


def prova_g10_spazi_dei_dati(nav, al_lavoro):  # noqa: F811
    dati, page = al_lavoro("cantina", "bozza"), nav.page
    w = dati["w"]
    with nav.controllo("/app/wine/…/compliance", "Ti manca un dato e devi pubblicare comunque?", "si apre la richiesta e niente è attaccato", "cantina"):
        page.goto(f"/app/wine/{w}/compliance")
        expect(page.locator(".qrfScoreBig")).to_have_text("Mancano 4 dati obbligatori")
        page.locator(".complianceOverrideRequest summary").click()
        expect(page.locator("#f-reason")).to_be_visible()
        coppie = [("#qrf-score-widget", ".complianceHeroCardTitle"), ("#f-reason", ".complianceOverrideRequest .btn")]
        spazi = {coppia: distanza(page, *coppia) for coppia in coppie}
        # I valori nutrizionali stanno in un'altra scheda della stessa pagina.
        page.locator('.qrfWizardStep[href$="#nutrizione"]').click()
        expect(page.locator(".nutritionEstimator")).to_be_visible()
        avviso = (".note:has(+ .nutritionEstimator)", ".nutritionEstimator")
        spazi[avviso] = distanza(page, *avviso)
        assert all(10 <= spazio <= 40 for spazio in spazi.values()), spazi
        senza_scorrere(page)
