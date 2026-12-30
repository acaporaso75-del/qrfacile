"""Dati del vino: stessi gruppi e stesso conteggio in ogni pagina, storico con date italiane e parole semplici."""
import re
from datetime import datetime, timezone

import psycopg
import pytest
from test_g4_accesso_vino_nuovo import mondo  # noqa: F401 - fixture condivisa
from test_g4_sola_vista import whole
from test_g8_vista_vino import ALL, FULL, GLASS, MISSING, REPORT, VINO, pages, without_code  # noqa: F401
from test_ux_controllo_pubblicazione import ALLERGEN, BOTTLE, INGREDIENT, NUTRITION, STATES, site  # noqa: F401

from qrfacile_app import guided_flow, wine_compliance_advisor_ui, wine_compliance_engine_ui, wine_compliance_replay_ui, wine_flow_ui
from qrfacile_app.modules import switches
from qrfacile_app.services.wine_compliance_advisor import build_compliance_advice
from qrfacile_app.services.wine_compliance_explainability import run_explainable_wine_compliance

FIELDS = ["energia kJ", "energia kcal", "grassi", "acidi grassi saturi", "carboidrati", "zuccheri", "proteine", "sale"]
ROW = {"wine_id": 1, "wine_name": "Prova", "ingredient_count": 1, "allergen_count": 1,
       "nutrition": dict.fromkeys(("energy_kj", "energy_kcal", "fat", "saturates", "carbs", "sugars", "protein", "salt"), 0),
       "recycle_items": [{"component": "bottle", "product": "Vetro verde", "code": "GL 71"}]}


def review_rows(html):
    card = without_code(html).split("Stato:", 1)[1].split("Da verificare", 1)[0].split("Immagine fronte", 1)[0]
    return re.findall(r"<li>(?:<a [^>]*>)?<b>([^<]+)</b>", card)


# ---------------------------------------------------------------- ingrediente senza nome


@pytest.mark.parametrize("names, missing", [([""], ["Ingredienti"]), (["  ", None], ["Ingredienti"]), (["", "Uva"], []), (["Uva"], [])])
def test_a_list_row_counts_only_ingredients_with_a_name(names, missing):
    row = {**ROW, "ingredient_count": len(names), "ingredient_names": names}
    assert guided_flow.mandatory_missing(guided_flow.row_problems(row)) == missing
    written = {**row, "extra_ingredients": "Uva"}
    assert guided_flow.mandatory_missing(guided_flow.row_problems(written)) == []


def test_missing_allergens_do_not_hide_an_ingredient_without_name():
    row = {**ROW, "ingredient_names": [""], "allergen_count": 0}
    assert guided_flow.mandatory_missing(guided_flow.row_problems(row)) == ["Ingredienti", "Allergeni"]


@pytest.mark.integration
def test_every_page_tells_that_the_ingredient_has_no_name(pages):  # noqa: F811
    for statement in (INGREDIENT, ALLERGEN, NUTRITION, BOTTLE):
        pages.db.execute(statement)
    assert "ingredients" in guided_flow.completed_steps(71)
    pages.db.execute("UPDATE ingredients_master SET name=' ' WHERE id=1")
    assert pages.client.get("/api/wines/71/compliance-report").json()["mandatory_missing"] == ["Ingredienti"]
    assert not {"ingredients", "review"} & guided_flow.completed_steps(71)
    assert review_rows(pages.get(f"{VINO}/review")) == ["Ingredienti"]
    assert "Prima di pubblicare completa: ingredienti." in pages.get(pages.publish())
    assert pages.db.execute("SELECT status FROM qr_items WHERE id=61").fetchone()[0] == "bozza"
    pages.db.execute("INSERT INTO wine_meta(wine_id,extra_ingredients) VALUES (71,'Uva')")
    assert "ingredients" in guided_flow.completed_steps(71)
    pages.publish()
    assert pages.db.execute("SELECT status FROM qr_items WHERE id=61").fetchone()[0] == "attiva"


def dashboard_wine(world, winery, ingredients, name="Vino Riservato"):
    """A wine with every other data; ``ingredients`` are names of the general list, also empty."""
    wine = world.vino(winery, name)
    for statement in ("INSERT INTO wine_allergens(wine_id,custom_text) VALUES (%s,'Solfiti')", FULL.format(312, 75), GLASS,
                      "INSERT INTO wine_assets(wine_id,kind,img_thumb,updated_at) VALUES (%s,'front','x/thumb.webp',1)"):
        world.db.execute(statement, (wine["id"],))
    for ingredient in ingredients:
        world.db.execute("INSERT INTO ingredients_master(name) VALUES (%s) ON CONFLICT DO NOTHING", (ingredient,))
        world.db.execute("INSERT INTO wine_ingredients(wine_id,ingredient_id) SELECT %s,id FROM ingredients_master WHERE name=%s", (wine["id"], ingredient))
    return wine


@pytest.mark.integration
@pytest.mark.parametrize("ingredients, free_text, accepted", [
    ([""], "", False), (["", "  "], "", False), (["", "Uva"], "", True), ([""], "Uva", True), (["Uva"], "", True)])
def test_the_dashboard_judges_an_ingredient_without_name_like_the_server(mondo, ingredients, free_text, accepted):  # noqa: F811
    wine, owner = dashboard_wine(mondo, mondo.mia, ingredients), mondo.mia["titolare"]
    mondo.db.execute("INSERT INTO wine_meta(wine_id,extra_ingredients) VALUES (%s,%s)", (wine["id"], free_text))
    html = whole(mondo, owner, "/app/dashboard?view=full")
    assert html.count(f'id="wine-{wine["id"]}"') == 1
    assert ("Dati obbligatori completi" in html) is accepted
    assert ("Manca: ingredienti<" in html) is not accepted
    assert ("Pubblica pagina ufficiale" in html) is accepted
    assert mondo.invia(owner, f"/app/wine/{wine['id']}/publish").status_code == 303
    assert (mondo.uno("SELECT status FROM qr_items WHERE id=%s", (wine["qr"],)) == "attiva") is accepted


@pytest.mark.integration
def test_the_dashboard_reads_all_the_names_at_once(mondo, monkeypatch):  # noqa: F811
    done, execute = [], psycopg.Cursor.execute
    monkeypatch.setattr(psycopg.Cursor, "execute", lambda self, *a, **k: done.append(1) or execute(self, *a, **k))

    def queries():
        switches.clear_cache()  # dura 10 secondi: se scade fra i due conteggi, il secondo ha una lettura in piu'
        done.clear()
        html = whole(mondo, mondo.mia["titolare"], "/app/dashboard?view=full")
        return len(done), len(set(re.findall(r'id="wine-(\d+)"', html)))

    dashboard_wine(mondo, mondo.mia, ["", "Uva"])
    one = queries()
    for _ in range(4):
        dashboard_wine(mondo, mondo.mia, ["", "Uva"])
    assert one[1] == 1 and queries() == (one[0], 5)


@pytest.mark.integration
@pytest.mark.parametrize("role", ["winery", "studio", "collaborator"])
def test_the_dashboard_never_mixes_the_wines_of_another_winery(mondo, role):  # noqa: F811
    mine = dashboard_wine(mondo, mondo.mia, ["Uva"], "Vino Mio")
    other = dashboard_wine(mondo, mondo.altra, ["", "Uva"], "Vino Altrui")
    person = mondo.mia["titolare"] if role == "winery" else mondo.persona(role)
    if role != "winery":
        mondo.collega(person, mondo.mia)
    html = whole(mondo, person, "/app/dashboard?view=full")
    assert set(re.findall(r'id="wine-(\d+)"', html)) == {str(mine["id"])}
    assert "Vino Altrui" not in html and f"/app/wine/{other['id']}" not in html
    assert "Dati obbligatori completi" in html


# ---------------------------------------------------------------- stessi gruppi dappertutto


@pytest.mark.integration
def test_the_wine_page_names_the_same_data(pages):  # noqa: F811
    assert f"<b>Dati mancanti:</b> {', '.join(ALL).lower()}</div>" in pages.get(VINO)


# ---------------------------------------------------------------- piano di correzione


def plan(payload):
    advice = build_compliance_advice(run_explainable_wine_compliance(payload))
    return advice, without_code(wine_compliance_advisor_ui._advisor_html(71, advice, wine_name="Greco <b>"))


def test_the_plan_speaks_plain_italian_and_keeps_the_codes_closed():
    advice, html = plan({"nutrition": {"energy_kj": -1, "energy_kcal": -1}})
    shown, closed = html.split("<details", 1)
    text = re.sub(r"<[^>]+>", " ", shown)
    assert not re.search(r"Compliance|Advisor|BLOCKING|HIGH|MEDIUM|INFO|QRF-|nutrition|ingredients|allergens|recycle|wine|vino 71|deterministic", text), text
    assert "Greco &lt;b&gt;" in shown and "non sostituiscono la revisione professionale" in shown
    cells = re.findall(r"<td[^>]*>([^<]*)</td>", shown)
    for name in ("Nome del vino", "Ingredienti", "Allergeni", "Valori nutrizionali", "Riciclabilità"):
        assert name in cells, name
    assert set(re.findall(r"caPriority \w+'>([^<]+)<", shown)) == {"Da correggere", "Da controllare"}
    # Nothing is lost: same actions, same order, same count, and the codes for the support.
    titles = re.findall(r"<td[^>]*><b>([^<]+)</b></td>", shown)
    assert titles == [a["title"] for a in advice["actions"]] and len(titles) == advice["total_actions"]
    assert f"<span>Da correggere</span><b>{advice['priority_counts']['BLOCKING']}</b>" in shown
    assert not closed.startswith(" open")
    for action in advice["actions"]:
        assert action["rule_id"] in closed and action["priority"] in closed and action["field"] in closed


def test_an_unknown_field_or_priority_is_never_shown_raw():
    advice = {"actions": [{"priority": "NEW", "field": "new.field", "title": "Prova", "rule_id": "R-9"}]}
    shown, closed = wine_compliance_advisor_ui._advisor_html(71, advice).split("<details", 1)
    assert "NEW" not in shown and "new.field" not in shown and "new.field" in closed


# ---------------------------------------------------------------- controllo finale


@pytest.mark.integration
@pytest.mark.parametrize("state", STATES)
def test_the_final_check_has_one_row_for_each_data(pages, state):  # noqa: F811
    for statement in STATES[state][1]:
        pages.db.execute(statement)
    review = pages.get(f"{VINO}/review")
    assert review_rows(review) == MISSING[state]
    if MISSING[state]:
        assert f"Prima di pubblicare completa: {', '.join(MISSING[state]).lower()}." in review
    box = pages.get(VINO).split("wineComplianceIssues'>", 1)[1].split("</ul>", 1)[0]
    assert re.findall(r"error'>Da completare</span>\s*<div>\s*<b>([^<]+)</b>", box) == MISSING[state]


@pytest.mark.integration
def test_the_final_check_still_names_every_missing_value(pages):  # noqa: F811
    review = pages.get(f"{VINO}/review")
    assert f"<b>Valori nutrizionali</b> — Da completare: {', '.join(FIELDS)}.</a>" in review
    for statement in (INGREDIENT, ALLERGEN, NUTRITION, BOTTLE):
        pages.db.execute(statement)
    pages.db.execute("UPDATE wine_nutrition SET salt=NULL")
    review = pages.get(f"{VINO}/review")
    assert review_rows(review) == ["Valori nutrizionali"] and "Da completare: sale." in review


def test_who_can_only_look_reads_which_values_are_missing():
    problems = guided_flow.publication_problems({}, ["allergeni", "grassi", "sale"])
    html = wine_flow_ui._check_rows(71, guided_flow.data_rows(problems), can_edit=False)
    assert html == "<ul><li><b>Allergeni</b></li><li><b>Valori nutrizionali</b> (grassi, sale)</li></ul>"
    assert "Mancano: allergeni, valori nutrizionali." in wine_flow_ui._view_only_text(problems)


def test_a_wrong_value_keeps_its_explanation():
    report = {"results": [{"status": "ERROR", "blocking": True, "rule_id": "QRF-ELABEL-NUT-002", "field": "nutrition.energy",
                           "title": "Valore energetico negativo", "remediation": "Correggere i valori energetici."}]}
    rows = guided_flow.data_rows(guided_flow.publication_problems(report, ["sale"]))
    assert [(r["step"], r["label"], r["detail"]) for r in rows] == [
        ("nutrition", "Valori nutrizionali", "Da completare: sale. Valore energetico negativo: Correggere i valori energetici.")]


def test_rows_follow_the_order_of_the_pages():
    problems = guided_flow.publication_problems({}, ["riciclabilità", "sale", "allergeni", "ingredienti"])
    assert guided_flow.mandatory_missing(problems) == [r["label"] for r in guided_flow.data_rows(problems)] == ALL


# ---------------------------------------------------------------- storico


@pytest.mark.parametrize("value, shown", [
    (datetime(2026, 12, 29, 7, 19, 31, tzinfo=timezone.utc), "29/12/2026 alle 08:19"),
    ("2026-08-07T22:30:00+00:00", "08/08/2026 alle 00:30"),
    ("2026-08-07T22:30:00Z", "08/08/2026 alle 00:30"),
    ("2026-08-07T22:30:00", "08/08/2026 alle 00:30"),
    ("non è una data", "—"), (None, "—"),
])
def test_dates_are_italian_and_in_italian_time(value, shown):
    assert wine_compliance_engine_ui.italian_datetime(value) == shown


def test_the_history_list_speaks_plain_italian():
    item = {"replay_id": "a", "created_at": datetime(2026, 12, 29, 7, 19, tzinfo=timezone.utc), "score": 91, "publishable": False, "integrity_valid": True}
    html = without_code(wine_compliance_replay_ui._history_html(71, [item, {**item, "score": None}], wine_name="Greco <b>"))
    assert re.findall(r"<th>([^<]+)</th>", html)[:3] == ["Data", "Completezza", "Pubblicabile"]
    assert ">29/12/2026 alle 08:19</td>" in html and ">91/100</td>" in html and "None" not in html
    assert "Greco &lt;b&gt;" in html
    for word in ("Score", "Hash", "Replay", "fotografi", "vino 71"):
        assert word.casefold() not in re.sub(r"<[^>]+>", " ", html).casefold(), word


def archived(monkeypatch, created_at):
    replay = {"replay_id": "a", "integrity_valid": True, "snapshot": {"created_at": created_at, "report": {**REPORT, "results": []}}}
    monkeypatch.setattr(wine_compliance_replay_ui, "_authorize_replay", lambda *a: ({"role": "winery", "email": "a@example.test", "credits": {}}, replay))
    return without_code(wine_compliance_replay_ui.compliance_replay_detail_page(None, "a").body.decode())


def test_the_archived_check_has_a_readable_date(monkeypatch):
    html = archived(monkeypatch, "2026-12-29T07:19:31.123456+00:00")
    assert html.count("29/12/2026 alle 08:19") == 2
    for word in ("2026-12-29", "UTC", "Hash", "ID verifica"):
        assert word not in html, word


def test_an_unreadable_date_never_becomes_the_date_of_today(monkeypatch):
    html = archived(monkeypatch, "rotta")
    assert "Data: —" in html and "Verifica del" not in html
