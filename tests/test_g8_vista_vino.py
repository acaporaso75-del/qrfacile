"""Pagine del vino: un solo conteggio dei dati mancanti, lo stesso che decide se si puo' pubblicare."""
import re

import psycopg
import pytest
from test_g4_accesso_vino_nuovo import mondo  # noqa: F401 - fixture condivisa
from test_g4_sola_vista import whole
from test_ux_controllo_pubblicazione import ALLERGEN, BOTTLE, INGREDIENT, NO_CODE, NUTRITION, STATES, site  # noqa: F401

from qrfacile_app import guided_flow, publish_routes, wine_compliance_engine_ui, wine_compliance_replay_ui, wine_flow_ui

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
    for word in ("PASS", "WARNING", "ERROR", "Score", "Master count", "Ingredienti dall’elenco", "R-1", "Evidenza"):
        assert word not in shown, word
    assert "Ingredienti dall’elenco" in closed and "Master count" not in closed and "R-1" in closed and not closed.startswith(" open")
    assert "Regolamento di prova" in shown and "non costituisce certificazione automatica" in shown


def test_missing_photo_sentence_ends_with_a_full_stop():
    html = wine_flow_ui._image_preview({}, "Immagine fronte")
    assert re.sub(r"<[^>]+>", "", html).startswith("Immagine fronte non caricata. Carica o sostituisci")


def test_packaging_without_code_is_a_correction():
    assert NO_CODE != BOTTLE
    item = {"status": "ERROR", "rule_id": "QRF-PACK-001"}
    assert wine_compliance_engine_ui._outcome(item, [])[0] == "Da correggere"
    assert wine_compliance_engine_ui._outcome({**item, "status": "WARNING"}, ["riciclabilità"])[0] == "Manca"


# ---------------------------------------------------------------- scheda, permesso di pubblicare e riquadri della pagina dati


@pytest.mark.integration
@pytest.mark.parametrize("state", STATES)
def test_the_wine_page_counts_like_the_data_page(pages, state):
    for statement in STATES[state][1]:
        pages.db.execute(statement)
    box = pages.get(VINO).split("wineComplianceDecisionBadge'>", 1)[1].split("</section>", 1)[0]
    assert int(re.search(r"<b>(\d+) errori", box)[1]) == len(MISSING[state])
    assert box.count("wineComplianceIssueStatus error'") == len(MISSING[state])


@pytest.mark.integration
def test_only_who_may_publish_is_told_so(pages, monkeypatch):
    api = "/api/wines/71/compliance-report"
    assert pages.client.get(api).json()["can_publish"] is True
    monkeypatch.setattr("qrfacile_app.wine_compliance_engine_ui.require_studio_wine_assignment", lambda *a: None)
    # The admin of the fixture has another winery active.
    for actor in ({"id": 3, "role": "studio"}, {"id": 5, "role": "admin"}, {"id": 2, "role": "winery"}):
        pages.user.update(actor)
        assert pages.client.get(api).json()["can_publish"] is False, actor
    pages.user.update({"id": 5, "role": "admin"})
    pages.db.execute("UPDATE users SET admin_active_winery_id=11 WHERE id=5")
    assert pages.client.get(api).json()["can_publish"] is True


@pytest.mark.integration
def test_the_request_form_is_written_once(pages):
    html = pages.get(f"{VINO}/compliance")
    assert html.count('id="f-reason"') == 1 and html.count("request-publish-override") == 1


def test_a_studio_is_not_told_to_publish_before_printing(monkeypatch):
    from test_g8_vista_altre import print_page

    code = {"gtin": "09506000134352", "lot": "L01", "status": "bozza"}
    assert "Prima pubblica questo lotto" in print_page(monkeypatch, code).text
    original = monkeypatch.setattr

    def as_studio(target, name, value, *args):
        original(target, name, (lambda *a: {"id": 9, "email": "s@example.test", "role": "studio"}) if name == "_require_export_access" else value, *args)

    text = print_page(type("Patch", (), {"setattr": staticmethod(as_studio)}), code).text
    assert "lo pubblica la cantina" in text and "Prima pubblica" not in text

# ---------------------------------------------------------------- storico


def test_the_archive_never_says_that_a_wine_can_be_published():
    good = {**REPORT, "publishable": True, "results": REPORT["results"][:2]}
    html = without_code(wine_compliance_engine_ui._report_html(good, archived=True))
    assert "<span>Pubblicabile</span><b>—</b>" in html and "<span>Dati da completare</span><b>—</b>" in html
    assert "<b>Sì</b>" not in html and "Conforme ai controlli automatici" not in html and wine_compliance_engine_ui.ARCHIVE_NOTE in html
    bad = without_code(wine_compliance_engine_ui._report_html(REPORT, archived=True))
    assert "<span>Pubblicabile</span><b>No</b>" in bad and "<span>Dati da completare</span><b>—</b>" in bad

    saved = {"created_at": "2026-08-07T10:00:00+00:00", "score": 70, "integrity_valid": True}
    items = [{**saved, "replay_id": "a", "publishable": True}, {**saved, "replay_id": "b", "publishable": False}]
    table = without_code(wine_compliance_replay_ui._history_html(71, items))
    cells = re.findall(r"<td[^>]*>([^<]*)</td>", table)
    assert "Sì" not in cells and cells.count("—") == 1 and cells.count("No") == 1
    assert wine_compliance_engine_ui.ARCHIVE_NOTE in table


def test_the_archived_page_uses_the_archive_words(monkeypatch):
    replay = {"replay_id": "a", "integrity_valid": True, "snapshot": {"report": {**REPORT, "publishable": True, "results": []}}}
    monkeypatch.setattr(wine_compliance_replay_ui, "_authorize_replay", lambda *a: ({"role": "winery", "email": "a@example.test", "credits": {}}, replay))
    html = wine_compliance_replay_ui.compliance_replay_detail_page(None, "a").body.decode()
    assert "<b>Sì</b>" not in html and wine_compliance_engine_ui.ARCHIVE_NOTE in html


# ---------------------------------------------------------------- cruscotto

NO_SALT = "INSERT INTO wine_nutrition(wine_id,energy_kj,energy_kcal,salt) VALUES (%s,312,75,NULL)"
FULL = "INSERT INTO wine_nutrition(wine_id,energy_kj,energy_kcal,fat,saturates,carbs,sugars,protein,salt) VALUES (%s,{},{},0,0,2,1,0,0)"
PACK = "INSERT INTO wine_recycle_items(wine_id,component,product,code) VALUES (%s,'bottle','{}','{}')"
GLASS = PACK.format("Vetro verde", "GL 71")
WINES = {
    "completo": (True, [FULL.format(312, 75), GLASS]),
    "senza sale": (False, [NO_SALT, GLASS]),
    "energia negativa": (False, [FULL.format(-312, -75), GLASS]),
    "imballaggio senza codice": (False, [FULL.format(312, 75), PACK.format("Vetro verde", "")]),
    "codice di un altro materiale": (False, [FULL.format(312, 75), PACK.format("Vetro verde", "PAP 20")]),
    "imballaggio vuoto": (False, [FULL.format(312, 75), PACK.format("", "-")]),
}


@pytest.mark.integration
@pytest.mark.parametrize("state", WINES)
def test_the_dashboard_offers_publishing_only_when_the_server_accepts(mondo, state):  # noqa: F811
    accepted, statements = WINES[state]
    wine, owner = mondo.vino(mondo.mia), mondo.mia["titolare"]
    mondo.db.execute("ALTER TABLE wine_nutrition ALTER salt DROP NOT NULL")  # as in older archives, read by the same gate
    for statement in ("INSERT INTO wine_meta(wine_id,extra_ingredients) VALUES (%s,'Uva')",
                      "INSERT INTO wine_allergens(wine_id,custom_text) VALUES (%s,'Solfiti')",
                      "INSERT INTO wine_assets(wine_id,kind,img_thumb,updated_at) VALUES (%s,'front','x/thumb.webp',1)", *statements):
        mondo.db.execute(statement, (wine["id"],))
    html = whole(mondo, owner, "/app/dashboard?view=full")
    assert ("Dati obbligatori completi" in html) is accepted
    assert ("Pubblica pagina ufficiale" in html) is accepted
    assert mondo.invia(owner, f"/app/wine/{wine['id']}/publish").status_code == 303
    status = mondo.uno("SELECT status FROM qr_items WHERE id=%s", (wine["qr"],))
    assert (status == "attiva") is accepted


@pytest.mark.integration
def test_more_wines_do_not_mean_more_queries(mondo, monkeypatch):  # noqa: F811
    done, execute = [], psycopg.Cursor.execute
    monkeypatch.setattr(psycopg.Cursor, "execute", lambda self, *a, **k: done.append(1) or execute(self, *a, **k))

    def queries():
        done.clear()
        whole(mondo, mondo.mia["titolare"], "/app/dashboard?view=full")
        return len(done)

    mondo.vino(mondo.mia)
    one = queries()
    for _ in range(4):
        mondo.vino(mondo.mia)
    assert queries() == one


def test_a_list_row_is_judged_by_the_function_of_the_server(monkeypatch):
    row = {"wine_id": 1, "wine_name": "Prova", "ingredient_count": 1, "allergen_count": 1,
           "nutrition": dict.fromkeys(("energy_kj", "energy_kcal", "fat", "saturates", "carbs", "sugars", "protein", "salt"), 0),
           "recycle_items": [{"component": "bottle", "product": "Vetro verde", "code": "GL 71"}]}
    assert guided_flow.row_problems(row) == []
    assert guided_flow.mandatory_missing(guided_flow.row_problems({**row, "wine_name": "", "nutrition": None, "recycle_items": None})) == [
        "Valori nutrizionali", "Riciclabilità", "Nome del vino"]
    gate = publish_routes._publication_missing_fields
    monkeypatch.setattr(publish_routes, "_publication_missing_fields", lambda cur, wine_id: [*gate(cur, wine_id), "zuccheri"])
    assert guided_flow.mandatory_missing(guided_flow.row_problems(row)) == ["Valori nutrizionali"]
    monkeypatch.setattr(publish_routes, "_publication_missing_fields", lambda cur, wine_id: cur.execute("SELECT 1 FROM altra_tabella"))
    assert guided_flow.row_problems(row) is None
