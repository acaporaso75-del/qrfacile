"""Il controllo finale non promette una pubblicazione che il server poi rifiuta."""
import re
import sys
from contextlib import nullcontext
from importlib import import_module
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

import psycopg
import pytest
from fastapi import Request
from fastapi.testclient import TestClient
from test_tenant_isolation import DDL

from qrfacile_app import csrf_core, guided_flow, wine_hub_ui

LABELS_FOR_WINE = wine_hub_ui._labels_for_wine
MANAGEMENT_MAP = wine_hub_ui._label_management_map
PAGES = ("wine_flow_ui", "wine_compliance_center_ui", "wine_hub_ui", "secure_publish_ui")
CAN_PUBLISH = "puoi pubblicare"
MACROS = "fat,saturates,carbs,sugars,protein,salt"
INGREDIENT = "INSERT INTO wine_ingredients VALUES (71,1)"
EXTRA_INGREDIENT = "INSERT INTO wine_meta(wine_id,extra_ingredients) VALUES (71,'Uva')"
ALLERGEN = "INSERT INTO wine_allergens VALUES (71,NULL,'Solfiti')"
SULFITES_FLAG = "UPDATE qr_wines SET contains_sulfites=true"
NUTRITION = f"INSERT INTO wine_nutrition(wine_id,energy_kj,energy_kcal,{MACROS}) VALUES (71,300,72,0,0,2,1,0,0)"
NEGATIVE = NUTRITION.replace("300,72", "-300,-72")
BOTTLE = "INSERT INTO wine_recycle_items VALUES (71,'bottle','Vetro verde','GL 71','','')"
NO_CODE = BOTTLE.replace("GL 71", "")
STATES = {
    "completo": (True, [INGREDIENT, ALLERGEN, NUTRITION, BOTTLE]),
    "ingredienti scritti a mano": (True, [EXTRA_INGREDIENT, ALLERGEN, NUTRITION, BOTTLE]),
    "solfiti dichiarati nel lotto": (True, [INGREDIENT, SULFITES_FLAG, NUTRITION, BOTTLE]),
    "vuoto": (False, []),
    "senza allergeni": (False, [INGREDIENT, NUTRITION, BOTTLE]),
    "senza imballaggi": (False, [INGREDIENT, ALLERGEN, NUTRITION]),
    "senza energia": (False, [INGREDIENT, ALLERGEN, BOTTLE]),
    "energia negativa": (False, [INGREDIENT, ALLERGEN, NEGATIVE, BOTTLE]),
    "imballaggio senza codice": (False, [INGREDIENT, ALLERGEN, NUTRITION, NO_CODE]),
}


@pytest.fixture
def site(local_test_database_url, monkeypatch):
    # The whole application, so that /app/wine/71 is the page really served.
    app = import_module("qrfacile_app.main").app
    user = {"id": 1, "role": "winery", "email": "a@example.invalid"}
    with psycopg.connect(local_test_database_url, autocommit=True) as db:
        db.execute("SET search_path TO pg_temp")
        db.execute(DDL)
        db.execute("""ALTER TABLE qr_wines ADD contains_sulfites bool, ADD contains_egg bool, ADD contains_milk bool;
            ALTER TABLE wine_labels ADD published_at bigint;
            ALTER TABLE qr_items ADD updated_at bigint;
            CREATE TEMP TABLE users(id int,admin_active_winery_id int);
            INSERT INTO users VALUES (5,22)""")
        for name, mod in list(sys.modules.items()):
            if name.startswith("qrfacile_app") and hasattr(mod, "pg"):
                monkeypatch.setattr(mod, "pg", lambda: nullcontext(db))
        for name in PAGES:
            monkeypatch.setattr(f"qrfacile_app.{name}.require_any_role", lambda *a, **k: user)
        monkeypatch.setattr("qrfacile_app.services.collaboration_access.require_wine_access", lambda *a: {})
        monkeypatch.setattr("qrfacile_app.wine_compliance_engine_ui.require_wine_access", lambda *a: {})
        monkeypatch.setattr("qrfacile_app.secure_publish_ui.create_and_persist_replay", lambda *a, **k: {})
        monkeypatch.setattr("qrfacile_app.secure_publish_ui.write_audit_event", lambda **k: None)
        monkeypatch.setattr("qrfacile_app.ui_shell._credits_for_email", lambda *a: None)
        monkeypatch.setattr("qrfacile_app.wine_hub_ui._labels_for_wine", lambda *a: [])
        monkeypatch.setattr("qrfacile_app.wine_hub_ui._label_management_map", lambda *a: {})
        monkeypatch.setattr("qrfacile_app.wine_hub_ui._connected_studios", lambda *a: [])
        token = csrf_core.csrf_token_for_request(Request({"type": "http", "headers": []}))
        with TestClient(app, follow_redirects=False, headers={"x-csrf-token": token}) as client:

            def get(path):
                response = client.get(path)
                assert response.status_code == 200, response.text
                return response.text

            def publish():
                response = client.post("/app/wine/71/publish")
                assert response.status_code == 303, response.text
                return response.headers["location"]

            yield SimpleNamespace(db=db, user=user, client=client, get=get, publish=publish)


def _status(db):
    return db.execute("SELECT status FROM qr_items WHERE id=61").fetchone()[0]


@pytest.mark.parametrize("state", STATES)
def test_screens_and_server_always_agree(site, state):
    publishable, statements = STATES[state]
    for statement in statements:
        site.db.execute(statement)
    review = site.get("/app/wine/71/review")
    hub = site.get("/app/wine/71")
    assert 'class=\'card wineComplianceCenter' in hub  # the page served by the app, not the bare function
    target = site.publish()

    assert ("Pubblicazione consentita" in hub) is publishable
    assert ("Pubblicazione bloccata" in hub) is not publishable
    assert _status(site.db) == ("attiva" if publishable else "bozza")
    assert (CAN_PUBLISH in review) is publishable
    assert ('action="/app/wine/71/publish"' in review) is publishable
    assert ('action="/app/wine/71/publish"' in hub) is publishable
    if publishable:
        assert urlsplit(target).path == "/app/wine/71/complete"
        return
    query = parse_qs(urlsplit(target).query)
    assert set(query) == {"err"}
    page = site.get(target)
    assert "Compliance Engine" not in page and "Pubblicazione non riuscita. Prima di pubblicare completa: " in page
    assert "role='alert'" in page and "<b>OK:</b>" not in page


def test_missing_data_are_one_list_with_links(site):
    for statement in (INGREDIENT, NUTRITION):
        site.db.execute(statement)
    review = site.get("/app/wine/71/review")
    assert "Prima di pubblicare completa: allergeni, riciclabilità." in review
    assert re.search(r'href="/app/wine/71/compliance#ingredienti"[^>]*><b>Allergeni</b>', review)
    assert re.search(r'href="/app/wine/71/compliance#riciclabilita"[^>]*><b>Riciclabilità</b>', review)
    assert "Allergeni non dichiarati" not in review
    assert "Pubblicazione non riuscita. Prima di pubblicare completa: allergeni, riciclabilità." in site.get(site.publish())


def test_fields_added_later_to_the_gate_are_followed(site, monkeypatch):
    """La PR 24 rende obbligatori altri valori nutrizionali."""
    for statement in STATES["completo"][1]:
        site.db.execute(statement)
    for name, mod in list(sys.modules.items()):
        if name.startswith("qrfacile_app") and hasattr(mod, "_publication_missing_fields"):
            monkeypatch.setattr(mod, "_publication_missing_fields", lambda *a: ["acidi grassi saturi", "sale"])
    review = site.get("/app/wine/71/review")
    assert CAN_PUBLISH not in review
    assert "Prima di pubblicare completa: valori nutrizionali." in review
    assert re.search(r'href="/app/wine/71/compliance#nutrizione"[^>]*><b>Valori nutrizionali</b> — Da completare: acidi grassi saturi, sale\.', review)
    hub = site.get("/app/wine/71")
    assert 'action="/app/wine/71/publish"' not in hub
    assert "Pubblicazione bloccata" in hub and "<b>Valori nutrizionali</b>" in hub
    assert "Da completare: acidi grassi saturi, sale." in hub and "<b>1 errori" in hub
    assert "Pubblicazione non riuscita. Prima di pubblicare completa: valori nutrizionali." in site.get(site.publish())
    assert _status(site.db) == "bozza"


def test_who_cannot_publish_is_not_invited_to(site):
    for statement in STATES["completo"][1]:
        site.db.execute(statement)
    for actor in ({"id": 3, "role": "studio"}, {"id": 5, "role": "admin"}):
        site.user.update(actor)
        review = site.get("/app/wine/71/review")
        assert CAN_PUBLISH not in review
        assert 'action="/app/wine/71/publish"' not in review


def test_unpublish_asks_first_and_reports_the_result(site):
    site.db.execute("UPDATE qr_items SET status='attiva' WHERE id=61")
    hub = site.get("/app/wine/71")
    form = re.search(r'<form[^>]*action="/app/wine/71/unpublish".*?</form>', hub, re.S).group()
    assert "return confirm(" in form and "Chi inquadra il QR non vedrà più i dati del vino." in form
    assert "Togli dalla pubblicazione" in form and "Rendi bozza" not in hub
    response = site.client.post("/app/wine/71/unpublish")
    assert response.status_code == 303 and _status(site.db) == "bozza"
    assert "non è più pubblicato" in site.get(response.headers["location"])


def test_unpublish_still_needs_csrf(site):
    site.db.execute("UPDATE qr_items SET status='attiva' WHERE id=61")
    del site.client.headers["x-csrf-token"]
    assert site.client.post("/app/wine/71/unpublish").status_code == 403
    assert _status(site.db) == "attiva"


def test_continue_opens_the_first_missing_data(site):
    def target():
        return re.search(r'href="([^"]+)">Continua compilazione', site.get("/app/wine/71")).group(1)

    assert target().endswith("/compliance#ingredienti")
    site.db.execute(INGREDIENT)
    site.db.execute(ALLERGEN)
    assert target().endswith("/compliance#nutrizione")
    site.db.execute(NUTRITION)
    assert target().endswith("/compliance#riciclabilita")
    site.db.execute(BOTTLE)
    site.db.execute("DELETE FROM wine_assets")
    assert target().endswith("/images")


def test_hub_has_one_main_action_and_keeps_the_rest_aside(site):
    hub = site.get("/app/wine/71")
    assert hub.count("btn btn-primary") == 1
    main, options = hub.split('<details class="wineHubMore"', 1)
    assert "+ Etichetta" not in main and "gestione-grafica\"" not in main
    assert "+ Etichetta" in options and 'id="gestione-grafica"' in options
    # wine_compliance_center_ui inserisce il suo riquadro prima di questo punto.
    assert '<div class="card wineHubActionBar">' in main


def test_pages_have_a_real_title_and_plain_words(site):
    for path in ("/app/wine/71", "/app/wine/71/review", "/app/wine/71/complete"):
        page = site.get(path)
        assert page.count("<h1") == 1, path
        visible = re.sub(r"<(script|style)\b.*?</\1>", "", page, flags=re.S)
        assert not re.search(r">[^<]*\b([Pp]review|Overview|Export|Step)\b[^<]*<", visible), path
    assert "Passo 6 di 7" in site.get("/app/wine/71/review")


def test_published_page_starts_from_the_printer_pdf(site):
    for statement in STATES["completo"][1]:
        site.db.execute(statement)
    page = site.get(site.publish())
    assert re.search(r'class="btn btn-primary"[^>]*>([^<]+)<', page).group(1) == "Scarica PDF per la tipografia"
    assert "Invialo per email" in page and "Torna alla scheda del vino" in page


def test_steps_follow_the_guide_and_name_the_current_one():
    assert [key for key, _label in guided_flow.STEPS] == [
        "wine", "ingredients", "nutrition", "recycling", "images", "review", "publish"]
    html = guided_flow.render_guided_stepper(71, "review")
    assert html.count('aria-current="step"') == 1
    assert re.search(r'href="/app/wine/71/review"[^>]*aria-current="step"', html)
    new_lot = guided_flow.render_guided_stepper(0, "wine")
    assert 'href="#"' not in new_lot and new_lot.count("<a ") == 1


def test_studio_sees_only_its_own_name_in_the_hub(site, monkeypatch):
    monkeypatch.setattr(wine_hub_ui, "_labels_for_wine", LABELS_FOR_WINE)
    monkeypatch.setattr(wine_hub_ui, "_label_management_map", MANAGEMENT_MAP)
    site.db.execute("""ALTER TABLE users ADD email text;
        INSERT INTO users(id,email) VALUES (3,'mio@example.invalid'),(4,'altro@example.invalid'),(6,'terzo@example.invalid');
        CREATE TEMP TABLE studios(user_id int,company_name text);
        INSERT INTO studios VALUES (3,'Studio Mio'),(4,'Studio Altro');
        CREATE TEMP TABLE label_collaborators(wine_label_id int,collaborator_user_id int,can_view bool,active bool,can_export bool);
        INSERT INTO label_collaborators VALUES (91,3,true,true),(91,4,true,true),(91,6,true,true);
        UPDATE users SET admin_active_winery_id=11 WHERE id=5""")
    others = ("Studio Altro", "altro@example.invalid", "terzo@example.invalid")
    for actor in ({"id": 1, "role": "winery"}, {"id": 5, "role": "admin"}):
        site.user.update(actor)
        page = site.get("/app/wine/71")
        assert "Studio Mio" in page and "Studio Altro" in page and "terzo@example.invalid" in page
    site.user.update({"id": 3, "role": "studio"})
    page = site.get("/app/wine/71")
    assert "Assegnato a: Studio Mio" in page
    assert not [name for name in others if name in page]


def test_hub_box_lists_what_the_server_misses_once(site):
    for statement in (INGREDIENT, NUTRITION):
        site.db.execute(statement)
    box = site.get("/app/wine/71").split("wineComplianceIssues'>", 1)[1].split("</ul>", 1)[0]
    assert box.count("<b>Allergeni</b>") == box.count("<b>Riciclabilità</b>") == 1
    assert "Allergeni non dichiarati" not in box and "Informazioni ambientali assenti" not in box
    assert "ERROR" not in box and "WARNING" not in box


def test_hub_box_does_not_promise_a_studio_that_it_can_publish(site, monkeypatch):
    for statement in STATES["completo"][1]:
        site.db.execute(statement)
    monkeypatch.setattr(wine_hub_ui, "_studio_can_access_wine", lambda *a: True)
    site.db.execute("CREATE TEMP TABLE label_collaborators(wine_label_id int,collaborator_user_id int,can_view bool,active bool,can_export bool)")
    site.user.update({"id": 3, "role": "studio"})
    hub = site.get("/app/wine/71")
    assert "Pubblicazione consentita" not in hub and "Dati obbligatori completi" in hub


@pytest.mark.parametrize("code", ["", "-"])
def test_packaging_without_code_is_not_a_completed_step(site, code):
    for statement in (INGREDIENT, ALLERGEN, NUTRITION, BOTTLE):
        site.db.execute(statement)
    assert "recycling" in guided_flow.completed_steps(71)
    site.db.execute("UPDATE wine_recycle_items SET code=%s", (code,))
    assert not {"recycling", "review"} & guided_flow.completed_steps(71)
    assert "ingredients" in guided_flow.completed_steps(71)


def test_engine_refusal_lists_also_the_fields_of_the_gate(site):
    """Senza ingredienti rifiuta il motore; allergeni e imballaggi non devono sparire."""
    site.db.execute(NUTRITION)
    page = site.get(site.publish())
    assert "Pubblicazione non riuscita. Prima di pubblicare completa: ingredienti, allergeni, riciclabilità." in page


def test_links_cannot_write_messages_in_the_pages(site):
    for path in ("/app/wine/71", "/app/wine/71/review"):
        page = site.get(path + "?msg=TestoEstraneo&err=TestoEstraneo")
        assert "TestoEstraneo" not in page
        assert "Operazione non riuscita. Riprova." in page


def test_management_messages_still_reach_the_hub(site):
    site.db.execute("""CREATE TEMP TABLE label_collaborators(
        wine_label_id int,collaborator_user_id int,can_view bool,active bool)""")
    response = site.client.post("/app/wine/71/management/set", data={"management_value": "sconosciuta"})
    assert response.status_code == 303
    assert "Scelta non valida" in site.get(response.headers["location"].split("#")[0])
