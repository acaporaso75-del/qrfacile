"""SEC-001. PostgreSQL temporary tables and an isolated upload directory."""
from contextlib import nullcontext
from io import BytesIO

import psycopg
import pytest
from fastapi import FastAPI, HTTPException, Request
from fastapi.testclient import TestClient
from PIL import Image

from qrfacile_app import (
    auth_core, csrf_core, gs1_ui, premium_ui, recycling_validation_ui,
    wine_compliance_ui, wine_images_ui, wine_master_ui,
)

MODULES = (gs1_ui, premium_ui, recycling_validation_ui, wine_compliance_ui,
           wine_images_ui, wine_master_ui)
CASES = [
    ("GET", "wine/71/images", "view"),
    ("POST", "wine/71/images/upload", "edit"),
    ("POST", "wine/71/images/delete", "edit"),
    ("GET", "wine/71/compliance", "view"),
    ("POST", "wine/71/compliance/add-ingredient", "edit"),
    ("POST", "wine/71/compliance/add-allergen", "edit"),
    ("POST", "wine/71/compliance/save", "edit"),
    ("POST", "new-wine", "create"),
    ("POST", "new-label/create", "create"),
    ("POST", "new-wine-master", "create"),
    ("GET", "wine-formats", "create"),
    ("GET", "wine-formats/template", "create"),
    ("POST", "wine-formats", "create"),
    ("POST", "wine-formats/import", "create"),
    ("POST", "wine-formats/import/confirm", "create"),
]
ACTORS = {
    "A": (1, "winery"), "B": (2, "winery"), "S": (3, "studio"),
    "C": (4, "collaborator"), "admin": (5, "admin"),
}
DDL = """
CREATE TEMP TABLE wineries(id int, owner_user_id int, name text);
INSERT INTO wineries VALUES (11,1,'A'), (22,2,'B');
CREATE TEMP TABLE studio_clients(studio_user_id int, winery_id int, can_view bool, can_edit bool, can_create bool);
INSERT INTO studio_clients VALUES (3,11,true,false,true),(4,11,true,true,false);
CREATE TEMP TABLE qr_items(id int,slug text);
INSERT INTO qr_items VALUES (61,'synthetic');
CREATE TEMP TABLE qr_wines(id int, winery_id int, qr_item_id int, wine_name text, vintage text, lot text);
INSERT INTO qr_wines VALUES (71,11,61,'Test','2025','TEST');
CREATE TEMP TABLE wine_assets(id serial,wine_id int,kind text,img_original text,img_optimized text,img_thumb text,updated_at bigint, UNIQUE(wine_id,kind));
INSERT INTO wine_assets(wine_id,kind) VALUES (71,'front');
CREATE TEMP TABLE credit_ledger(user_id int,credit_type text,delta int);
INSERT INTO credit_ledger VALUES (1,'wine',4);
CREATE TEMP VIEW available_credit_ledger AS SELECT * FROM credit_ledger;
CREATE TEMP TABLE wines_master(id serial,winery_id int,name text,created_at bigint,updated_at bigint);
INSERT INTO wines_master(id,winery_id,name) VALUES (81,11,'Master');
CREATE TEMP TABLE ingredients_master(id int,name text);
INSERT INTO ingredients_master VALUES (1,'Test');
CREATE TEMP TABLE allergens_master(id int,name text);
CREATE TEMP TABLE wine_ingredients(wine_id int,ingredient_id int);
CREATE TEMP TABLE wine_allergens(wine_id int,allergen_id int,custom_text text);
CREATE TEMP TABLE wine_nutrition(wine_id int,energy_kj int,energy_kcal int,fat int,saturates int,carbs int,sugars int,protein int,salt int);
CREATE TEMP TABLE wine_meta(wine_id int,extra_ingredients text,story_text text,public_theme text);
CREATE TEMP TABLE wine_recycle_items(wine_id int,component text,product text,code text,extra_code text,note text);
CREATE TEMP TABLE wine_labels(id int,wine_id int,winery_id int);
"""


@pytest.fixture
def tenants(local_test_database_url, tmp_path, monkeypatch):
    app = FastAPI()
    app.state.gs1_print = True
    with psycopg.connect(local_test_database_url, autocommit=True) as db:
        db.execute("SET search_path TO pg_temp")
        db.execute(DDL)
        for mod in (auth_core, *MODULES):
            monkeypatch.setattr(mod, "pg", lambda: nullcontext(db))
        for mod in MODULES:
            app.include_router(mod.router)
        monkeypatch.setattr(wine_images_ui, "get_uploads_dir", lambda: tmp_path)
        folder = tmp_path / "wine_assets/71/front"
        folder.mkdir(parents=True)
        for name in ("original.png", "thumb.webp", "optimized.jpg"):
            (folder / name).write_bytes(b"synthetic")

        def snapshot():
            tables = db.execute("SELECT relname FROM pg_class WHERE relnamespace=pg_my_temp_schema() AND relkind='r'").fetchall()
            rows = {name: db.execute(psycopg.sql.SQL("SELECT * FROM {} ORDER BY ctid").format(
                psycopg.sql.Identifier(name))).fetchall() for (name,) in tables}
            return rows, {p: p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()}

        with TestClient(app, follow_redirects=False) as client:
            yield client, snapshot, db


def exercise(client, method, path):
    data = dict(winery_id=11, wine_id=71, wine_master_id=81, volume_ml=750,
                lot="TEST", name="Test", kind="front", payload="[]", signature="invalid")
    if method == "GET":
        return client.get("/app/" + path, params=data)
    buf = BytesIO()
    Image.new("RGB", (80, 80)).save(buf, "PNG")
    files = {key: ("test.png", buf.getvalue(), "image/png") for key in ("image", "file")}
    token = csrf_core.csrf_token_for_request(Request({"type": "http", "headers": []}))
    return client.post("/app/" + path, data=data, files=files, headers={"x-csrf-token": token})


@pytest.mark.parametrize("method,path,need", CASES)
@pytest.mark.parametrize("actor", ACTORS)
def test_tenant_routes(tenants, monkeypatch, method, path, need, actor):
    client, snapshot, db = tenants
    uid, role = ACTORS[actor]
    monkeypatch.setattr(auth_core, "get_current_user", lambda request: dict(id=uid, role=role))
    allowed = actor in ("A", "admin") or (actor == "S" and need != "edit") or (actor == "C" and need != "create")
    # For allowed users stop after the real gate. Denied requests run unmodified.
    if allowed:
        def checkpoint(request, roles, **kw):
            user = auth_core.require_any_role(request, roles, **kw)
            if kw.get("winery_id") is not None:
                assert kw == {"winery_id": 11, "need": need}
                raise HTTPException(200, "authorized")
            return user
        for mod in MODULES:
            monkeypatch.setattr(mod, "require_any_role", checkpoint)
    before = snapshot()
    response = exercise(client, method, path)
    assert snapshot() == before
    if allowed:
        assert response.json() == {"detail": "authorized"}
    else:
        assert response.status_code in (403, 404)


def test_delete_real_effect(tenants, monkeypatch):
    client, snapshot, db = tenants
    for uid, expected in ((2, 403), (1, 303)):
        monkeypatch.setattr(auth_core, "get_current_user", lambda request: dict(id=uid, role="winery"))
        response = exercise(client, "POST", "wine/71/images/delete")
        rows, files = snapshot()
        assert (response.status_code, len(rows["wine_assets"]), len(files)) == (
            expected, int(uid == 2), 3 if uid == 2 else 0)
