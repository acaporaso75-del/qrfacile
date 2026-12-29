"""Pagine del vino: un solo conteggio dei dati mancanti, lo stesso che decide se si puo' pubblicare."""
import re

import pytest
from test_ux_controllo_pubblicazione import ALLERGEN, BOTTLE, INGREDIENT, NO_CODE, NUTRITION, STATES, site  # noqa: F401

from qrfacile_app import guided_flow, wine_compliance_engine_ui, wine_flow_ui

ALL = ["Ingredienti", "Allergeni", "Valori nutrizionali", "Riciclabilità"]
MISSING = {
    "completo": [], "ingredienti scritti a mano": [], "solfiti dichiarati nel lotto": [], "vuoto": ALL,
    "senza allergeni": ["Allergeni"], "senza imballaggi": ["Riciclabilità"], "senza energia": ["Valori nutrizionali"],
    "energia negativa": ["Valori nutrizionali"], "imballaggio senza codice": ["Riciclabilità"],
}
VINO = "/app/wine/71"


def without_code(html):
    return re.sub(r"(?s)<(style|script)\b.*?</\1>", " ", html)


@pytest.fixture
def pages(site, monkeypatch):  # noqa: F811
    site.db.execute("ALTER TABLE qr_wines ADD IF NOT EXISTS alcohol text, ADD IF NOT EXISTS volume_ml int")
    for name in ("wine_compliance_ui", "wine_compliance_engine_ui", "export_qr_ui", "wine_images_ui"):
        monkeypatch.setattr(f"qrfacile_app.{name}.require_any_role", lambda *a, **k: site.user)
    monkeypatch.setattr("qrfacile_app.export_qr_ui._require_export_access", lambda *a: site.user)
    for name in ("wine_compliance_ui", "export_qr_ui"):
        monkeypatch.setattr(f"qrfacile_app.{name}._balances", lambda *a: {"wine": 1, "generic": 0})
    return site


@pytest.mark.integration
@pytest.mark.parametrize("state", STATES)
def test_every_page_counts_the_same_missing_data(pages, state):
    publishable, statements = STATES[state]
    for statement in statements:
        pages.db.execute(statement)
    missing = MISSING[state]
    assert publishable is not bool(missing)
    report = pages.client.get("/api/wines/71/compliance-report").json()
    assert report["mandatory_missing"] == missing

    data = without_code(pages.get(f"{VINO}/compliance"))
    # The box is written at the top and again before the final check.
    boxes = data.split('class="complianceSummaryBox')[1:]
    assert len(boxes) == 2
    for box in boxes:
        assert re.findall(r'(?s)complianceStatusChip todo".*?<b>!</b>\s*([^<]+?)\s*<', box) == missing
    assert ("Dati obbligatori completi" in data) is publishable

    export = without_code(pages.get(f"{VINO}/export"))
    assert ('class="exportStep done"' in export) is publishable
    assert ("Da completare" in export) is not publishable
    assert "Completati o verificati" not in export

    page = without_code(pages.get(f"{VINO}/compliance-report"))
    name = pages.db.execute("SELECT wine_name FROM qr_wines WHERE id=71").fetchone()[0]
    assert name and f"Vino: <b>{name}</b>" in page.split("<details", 1)[0]
    assert (f"<span>Pubblicabile</span><b>{'Sì' if publishable else 'No'}</b>") in page
    assert f"<span>Dati da completare</span><b>{len(missing)}</b>" in page
    assert (">Manca<" in page or ">Da correggere<" in page) is not publishable
    pages.publish()
    status = pages.db.execute("SELECT status FROM qr_items WHERE id=61").fetchone()[0]
    assert (status == "attiva") is publishable


@pytest.mark.integration
def test_when_the_data_cannot_be_checked_nothing_is_called_complete(pages, monkeypatch):
    for statement in (INGREDIENT, ALLERGEN, NUTRITION, BOTTLE):
        pages.db.execute(statement)

    def broken(*_args):
        raise RuntimeError("prova")

    monkeypatch.setattr("qrfacile_app.publish_routes._publication_missing_fields", broken)
    assert pages.client.get("/api/wines/71/compliance-report").json()["mandatory_missing"] is None
    data, export = pages.get(f"{VINO}/compliance"), pages.get(f"{VINO}/export")
    assert "Controllo dei dati non disponibile" in data and "Dati obbligatori completi" not in data
    assert "Stato non disponibile" in export and 'class="exportStep done"' not in export
    assert "<b>Sì</b>" not in pages.get(f"{VINO}/compliance-report")


def test_nutrition_fields_are_one_item_for_the_winery():
    problems = guided_flow.publication_problems({}, ["ingredienti", "allergeni", "energia kJ", "grassi", "sale", "riciclabilità"])
    assert guided_flow.mandatory_missing(problems) == ALL
    assert guided_flow.mandatory_missing([]) == []


@pytest.mark.parametrize("number", range(1, 8))
def test_the_current_step_is_written_in_words(number):
    key, label = guided_flow.STEPS[number - 1]
    html = without_code(guided_flow.render_guided_stepper(71, key))
    assert f"Passo {number} di 7: {label}" in html
    assert html.count("<a ") == 7


REPORT = {
    "score": 70, "publishable": False, "engine_version": "e1", "counts": {"PASS": 1, "WARNING": 1, "ERROR": 1},
    "results": [
        {"status": "PASS", "rule_id": "R-1", "title": "Uno", "evidence": {"master_count": 1}},
        {"status": "WARNING", "rule_id": "R-2", "title": "Due", "field": "nutrition"},
        {"status": "ERROR", "rule_id": "QRF-ELABEL-ING-001", "title": "Tre", "field": "ingredients", "blocking": True,
         "knowledge": [{"reference": "Regolamento di prova", "article": "Articolo 1"}]},
    ],
}


def test_report_speaks_italian_and_keeps_the_proofs_closed():
    html = without_code(wine_compliance_engine_ui._report_html(REPORT))
    shown, closed = html.split("<details", 1)
    assert re.findall(r"ceBadge \w+'>([^<]+)<", shown) == ["A posto", "Da controllare", "Manca"]
    for word in ("PASS", "WARNING", "ERROR", "Score", "Master count", "R-1", "Evidenza"):
        assert word not in shown, word
    assert "Master count" in closed and "R-1" in closed and not closed.startswith(" open")
    assert "Regolamento di prova" in shown and "non costituisce certificazione automatica" in shown


def test_missing_photo_sentence_ends_with_a_full_stop():
    html = wine_flow_ui._image_preview({}, "Immagine fronte")
    assert re.sub(r"<[^>]+>", "", html).startswith("Immagine fronte non caricata. Carica o sostituisci")


def test_packaging_without_code_is_a_correction():
    assert NO_CODE != BOTTLE
    item = {"status": "ERROR", "rule_id": "QRF-PACK-001"}
    assert wine_compliance_engine_ui._outcome(item, [])[0] == "Da correggere"
    assert wine_compliance_engine_ui._outcome({**item, "status": "WARNING"}, ["riciclabilità"])[0] == "Manca"
