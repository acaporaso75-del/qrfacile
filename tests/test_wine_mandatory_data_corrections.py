"""Ingredient order, complete nutrition and corrections of mandatory wine data."""
import re
from contextlib import nullcontext
from pathlib import Path

import psycopg
import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from psycopg.rows import dict_row
from test_tenant_isolation import DDL

from qrfacile_app import (
    auth_core,
    csrf_core,
    public,
    recycling_validation_ui,
    wine_compliance_engine_ui,
    wine_compliance_ui,
)
from qrfacile_app.publish_routes import _publication_missing_fields
from qrfacile_app.services.nutrition_validation import validate_nutrition_form

MIGRATION = Path("sql/2026_wine_ingredient_position.sql")
MACROS = ("fat", "saturates", "carbs", "sugars", "protein", "salt")
FULL = {"energy_kj": "300", "energy_kcal": "72", **dict.fromkeys(MACROS, "0")}
SETUP = """
ALTER TABLE qr_wines ADD contains_sulfites bool, ADD contains_egg bool, ADD contains_milk bool,
  ADD alcohol text, ADD volume_ml int;
ALTER TABLE wineries ADD logo_path text;
ALTER TABLE wine_meta ADD updated_at bigint, ADD UNIQUE (wine_id);
ALTER TABLE wine_nutrition ADD updated_at bigint, ADD UNIQUE (wine_id);
ALTER TABLE wine_ingredients ADD UNIQUE (wine_id, ingredient_id);
TRUNCATE ingredients_master;
INSERT INTO ingredients_master VALUES (1,'Uva'),(2,'Acido tartarico'),(3,'Mosto concentrato');
INSERT INTO allergens_master VALUES (1,'Solfiti'),(2,'Latte');
"""


@pytest.fixture
def site(local_test_database_url, monkeypatch):
    with psycopg.connect(local_test_database_url, row_factory=dict_row) as db:
        db.execute("SET search_path TO pg_temp")
        db.execute(DDL + SETUP)
        db.commit()
        for mod in (auth_core, public, recycling_validation_ui, wine_compliance_engine_ui, wine_compliance_ui):
            monkeypatch.setattr(mod, "pg", lambda: nullcontext(db))
        monkeypatch.setattr(auth_core, "get_current_user", lambda request: {"id": 1, "role": "winery"})
        monkeypatch.setattr(wine_compliance_engine_ui, "require_wine_access", lambda *a: None)
        # The production lookup is limited to the public schema, not to temporary tables.
        monkeypatch.setattr(public, "_pick_first_col", lambda *a: "name")
        app = FastAPI()
        app.include_router(wine_compliance_ui.router)
        app.include_router(recycling_validation_ui.router)
        app.include_router(public.router)
        with TestClient(app, follow_redirects=False) as client:
            yield client, db


def migrate(db):
    for statement in MIGRATION.read_text().replace("BEGIN;", "").replace("COMMIT;", "").split(";"):
        if statement.strip():
            db.execute(statement)
    db.commit()


def post(client, action, **data):
    token = csrf_core.csrf_token_for_request(Request({"type": "http", "headers": []}))
    response = client.post(f"/app/wine/71/compliance/{action}", data=data, headers={"x-csrf-token": token})
    assert response.status_code == 303, response.text
    return response.headers["location"]


def engine_order():
    return wine_compliance_engine_ui._load_payload(71, {"id": 1, "role": "winery"})["ingredients"]


def public_text(client, db):
    db.execute("UPDATE qr_items SET status='attiva' WHERE id=61")
    db.commit()
    response = client.get("/e/synthetic")
    assert response.status_code == 200
    return response.text


def assert_public_order(client, db, *names):
    text = public_text(client, db)
    assert ", ".join(names).lower() in re.sub(r"<[^>]+>", "", text).lower()


def fill(client, *names):
    for name in names:
        post(client, "add-ingredient", name=name)


def test_ingredients_keep_the_order_chosen_by_the_winery(site):
    client, db = site
    migrate(db)
    fill(client, "Uva", "Mosto concentrato", "Acido tartarico")
    assert engine_order() == ["Uva", "Mosto concentrato", "Acido tartarico"]
    assert_public_order(client, db, "Uva", "Mosto concentrato", "Acido tartarico")


def test_ingredient_can_be_moved(site):
    client, db = site
    migrate(db)
    fill(client, "Acido tartarico", "Uva")
    post(client, "move-ingredient", ingredient_id=1, direction="up")
    assert engine_order() == ["Uva", "Acido tartarico"]
    post(client, "move-ingredient", ingredient_id=1, direction="up")
    assert engine_order() == ["Uva", "Acido tartarico"]
    post(client, "move-ingredient", ingredient_id=1, direction="down")
    assert engine_order() == ["Acido tartarico", "Uva"]


def test_existing_labels_do_not_change_until_reordered_and_new_items_go_last(site):
    client, db = site
    db.execute("INSERT INTO wine_ingredients VALUES (71,1),(71,3)")
    db.commit()
    migrate(db)
    migrate(db)
    assert engine_order() == ["Mosto concentrato", "Uva"]
    fill(client, "Acido tartarico")
    assert engine_order() == ["Mosto concentrato", "Uva", "Acido tartarico"]


def test_pages_and_corrections_work_before_the_migration(site):
    client, db = site
    fill(client, "Uva", "Acido tartarico")
    assert engine_order() == ["Acido tartarico", "Uva"]
    assert_public_order(client, db, "Acido tartarico", "Uva")
    page = client.get("/app/wine/71/compliance").text
    assert "remove-ingredient" in page
    assert "/move-ingredient" not in page
    post(client, "move-ingredient", ingredient_id=1, direction="up")
    post(client, "remove-ingredient", ingredient_id=2)
    assert engine_order() == ["Uva"]


def test_wrong_ingredient_can_be_removed_and_is_logged(site, monkeypatch):
    client, db = site
    migrate(db)
    events = []
    monkeypatch.setattr(wine_compliance_ui, "write_audit_event", lambda **kw: events.append(kw), raising=False)
    fill(client, "Uva", "Acido tartarico")
    post(client, "remove-ingredient", ingredient_id=2)
    assert engine_order() == ["Uva"]
    assert [(e["action"], e["resource_id"], e["metadata"]) for e in events] == [
        ("wine_ingredient_removed", 71, {"before": ["Uva", "Acido tartarico"], "after": ["Uva"]})]


@pytest.mark.parametrize("name", ["Latte", "Voce scritta a mano"])
def test_wrong_allergen_can_be_removed(site, name):
    client, db = site
    post(client, "add-allergen", name="Solfiti")
    post(client, "add-allergen", name=name)
    assert "remove-allergen" in client.get("/app/wine/71/compliance").text
    post(client, "remove-allergen", name=name)
    assert wine_compliance_ui._load_page_data(71)["allergens"] == ["Solfiti"]


def test_published_label_never_loses_its_last_mandatory_entry(site):
    client, db = site
    migrate(db)
    fill(client, "Uva")
    post(client, "add-allergen", name="Solfiti")
    db.execute("UPDATE qr_items SET status='attiva' WHERE id=61")
    db.commit()
    assert "Non%20rimosso" in post(client, "remove-ingredient", ingredient_id=1)
    assert "Non%20rimosso" in post(client, "remove-allergen", name="Solfiti")
    data = wine_compliance_ui._load_page_data(71)
    assert (engine_order(), data["allergens"]) == (["Uva"], ["Solfiti"])
    fill(client, "Mosto concentrato")
    post(client, "remove-ingredient", ingredient_id=1)
    assert engine_order() == ["Mosto concentrato"]


@pytest.mark.parametrize("field", MACROS)
def test_blank_nutrition_value_is_an_error_not_a_zero(field):
    result = validate_nutrition_form({**FULL, field: " "})
    assert [(issue.field, issue.code) for issue in result.errors] == [(field, "required")]


def test_explicit_zero_is_accepted():
    assert not validate_nutrition_form(FULL).errors


def test_save_with_blank_value_keeps_the_previous_data(site):
    client, db = site
    db.execute("INSERT INTO wine_nutrition VALUES (71,300,72,1,1,1,1,1,1)")
    db.commit()
    assert "Zuccheri" in post(client, "save", **{**FULL, "sugars": ""})
    assert db.execute("SELECT sugars FROM wine_nutrition").fetchone() == {"sugars": 1}


@pytest.mark.parametrize("field,label", list(zip(MACROS, (
    "grassi", "acidi grassi saturi", "carboidrati", "zuccheri", "proteine", "sale"))))
def test_publication_requires_the_whole_nutrition_declaration(site, field, label):
    _, db = site
    db.execute("INSERT INTO wine_nutrition VALUES (71,300,72,0,0,0,0,0,0)")
    with db.cursor() as cur:
        assert label not in _publication_missing_fields(cur, 71)
        cur.execute(f"UPDATE wine_nutrition SET {field}=NULL")
        assert label in _publication_missing_fields(cur, 71)
