"""Only the local, disposable PostgreSQL fixture is accepted."""

import secrets
from pathlib import Path

import psycopg
import pytest
from fastapi import HTTPException, Request
from psycopg.rows import dict_row

from qrfacile_app import public
from qrfacile_app.services import collaboration_access as access
from qrfacile_app.shield import urls, wine
from tests.test_vertical_modules_migration import _database_url

pytestmark = pytest.mark.integration


@pytest.fixture()
def lab(monkeypatch):
    url = _database_url()
    schema = "wine_qa_" + secrets.token_hex(6)
    with psycopg.connect(url, autocommit=True, row_factory=dict_row) as db:
        db.execute("CREATE SCHEMA " + schema)
        db.execute("SET search_path TO " + schema)
        monkeypatch.setenv("PGOPTIONS", "-c search_path=" + schema)
        for k, v in {
            "DATABASE_URL": url,
            "SHIELD_ENABLED": "1",
            "SHIELD_WINE_ENABLED": "1",
            "SHIELD_ENFORCEMENT_MODE": "ENFORCE",
            "SHIELD_WINE_KEY": secrets.token_hex(32),
            "SHIELD_MARTA_ENABLED": "0",
        }.items():
            monkeypatch.setenv(k, v)
        migration = Path(__file__).parents[1] / "sql/2026_shield_v1.sql"
        for _ in range(2):
            db.execute(migration.read_text(encoding="utf-8"))
        db.execute("""
        CREATE TABLE users(id int,email_verified int,created_at bigint,role text,admin_active_winery_id int);
        INSERT INTO users VALUES(7,1,1,'studio',NULL),(8,1,1,'studio',NULL),(9,1,1,'admin',11),(10,1,1,'admin',22);
        CREATE TABLE wineries(id int,owner_user_id int,name text,logo_path text);
        INSERT INTO wineries VALUES(11,1,'Demo','logo.png'),(22,2,'Demo 2',NULL);
        CREATE TABLE qr_items(id int,slug text,status text,owner_user_id int,qr_type text);
        INSERT INTO qr_items VALUES(31,'QA','attiva',1,'wine');
        CREATE TABLE qr_wines(id int,qr_item_id int,winery_id int,wine_name text,vintage text,lot text,
            alcohol numeric,volume_ml int,contains_sulfites bool,contains_egg bool,contains_milk bool);
        INSERT INTO qr_wines VALUES(41,31,11,'Vino uno','2025','QA1',12,750,true,false,false);
        CREATE TABLE wine_meta(wine_id int,public_theme text,extra_ingredients text);
        INSERT INTO wine_meta VALUES(41,'minimal','Uva, conservante solfiti');
        CREATE TABLE wine_nutrition(wine_id int,energy_kj int,energy_kcal int,fat int,saturates int,carbs numeric,sugars numeric,protein int,salt int);
        INSERT INTO wine_nutrition VALUES(41,300,72,0,0,2.4,0.8,0,0);
        CREATE TABLE wine_allergens(wine_id int,custom_text text,allergen_id int);
        CREATE TABLE allergens_master(id int,name text);
        CREATE TABLE ingredients_master(id int,name text);
        CREATE TABLE wine_ingredients(wine_id int,ingredient_id int);
        CREATE TABLE wine_recycle_items(wine_id int,component text,product text,code text,extra_code text,note text);
        INSERT INTO wine_recycle_items VALUES(41,'bottle','Vetro incolore','GL 70','','');
        CREATE TABLE wine_assets(wine_id int,kind text,img_thumb text,img_optimized text,updated_at bigint);
        CREATE TABLE wine_labels(id int,wine_id int,winery_id int);
        INSERT INTO wine_labels VALUES(51,41,11),(52,41,22);
        CREATE TABLE studio_clients(studio_user_id int,winery_id int,can_edit bool,can_view bool);
        INSERT INTO studio_clients VALUES(7,11,true,true),(8,22,true,true);
        CREATE TABLE label_collaborators(wine_label_id int,collaborator_user_id int,active bool,can_view bool,can_edit bool,can_media bool,can_export bool);
        INSERT INTO label_collaborators VALUES(51,7,true,true,true,true,true),(52,8,true,true,true,true,true)
        """)
        yield db
        db.execute("DROP SCHEMA " + schema + " CASCADE")


def request(lang="it"):
    return Request(
        {
            "type": "http",
            "path": "/e/QA",
            "headers": [],
            "query_string": ("lang=" + lang).encode(),
        }
    )


def test_signed_wine(lab, monkeypatch):
    monkeypatch.setattr(public, "_pick_first_col", lambda *a: "name")
    for actor in (7, 10):
        with pytest.raises(HTTPException) as unauthorized:
            wine.candidate(lab, "QA", actor)
        assert unauthorized.value.status_code == 403
    _, fp = wine.candidate(lab, "QA", 9)
    first = wine.approve(lab, "QA", 9, fp)
    lab.execute("UPDATE qr_wines SET wine_name='Vino due'")
    with pytest.raises(HTTPException) as stale:
        wine.approve(lab, "QA", 9, fp)
    assert stale.value.status_code == 409
    _, fp = wine.candidate(lab, "QA", 9)
    second = wine.approve(lab, "QA", 9, fp)
    assert second > first
    import asyncio

    from fastapi import FastAPI

    from qrfacile_app.public_recycling_catalog_middleware import (
        PublicRecyclingCatalogMiddleware,
    )

    app = FastAPI()
    app.include_router(public.router)
    app.add_middleware(PublicRecyclingCatalogMiddleware)
    lab.execute("DELETE FROM wine_nutrition")

    async def get_label():
        messages = []

        async def send(message):
            messages.append(message)

        async def receive():
            await asyncio.Event().wait()

        await asyncio.wait_for(
            app(
                dict(
                    request("en").scope,
                    method="GET",
                    scheme="http",
                    asgi={"version": "3.0", "spec_version": "2.4"},
                ),
                receive,
                send,
            ),
            10,
        )
        return messages

    response = asyncio.run(get_label())
    body = b"".join(m.get("body", b"") for m in response)
    headers = dict(response[0]["headers"])
    assert response[0]["status"] == 200 and b"Vino Due" in body
    assert b"<script" not in body and b"set-cookie" not in headers
    assert b"no-store" in headers[b"cache-control"]
    lab.execute("UPDATE qr_items SET owner_user_id=2")
    with pytest.raises(HTTPException) as mismatch:
        public.public_label(request(), "QA")
    assert mismatch.value.status_code == 503
    lab.execute("UPDATE qr_items SET owner_user_id=1")
    with pytest.raises(HTTPException):
        wine.candidate(lab, "QA", 9)
    for lang in ("it", "en"):
        r = public.public_label(request(lang), "QA")
        assert "Vino Due" in r.body.decode() and f'lang="{lang}"' in r.body.decode()
        assert (
            "set-cookie" not in r.headers
            and b"<img" not in r.body
            and b"<script" not in r.body
        )
    lab.execute(
        "UPDATE shield_wine_labels SET signature='invalid' WHERE id=%s", (second,)
    )
    assert b"Vino Uno" in public.public_label(request(), "QA").body
    lab.execute("UPDATE qr_items SET status='sospesa'")
    assert b"Vino Uno" not in public.public_label(request(), "QA").body
    lab.execute("UPDATE qr_items SET status='attiva'")
    lab.execute("UPDATE qr_wines SET lot='QA2',wine_name='Altro lotto'")
    assert b"Vino Uno" not in public.public_label(request(), "QA").body
    lab.execute("UPDATE qr_wines SET lot='QA1'")
    lab.execute("UPDATE shield_wine_labels SET signature='invalid'")
    with pytest.raises(HTTPException) as invalid:
        public.public_label(request(), "QA")
    assert invalid.value.status_code == 503


def test_delegation(lab, monkeypatch):
    studio = {"id": 7, "role": "studio"}
    other = {"id": 8, "role": "studio"}
    assert access.require_label_permission(studio, 51, "media").can_edit
    assert access.require_wine_access(studio, 41, "edit")["winery_id"] == 11
    with pytest.raises(HTTPException):
        access.require_label_permission(studio, 51, "publish")
    with pytest.raises(HTTPException):
        access.require_wine_access(other, 41)
    with pytest.raises(HTTPException):
        access.require_label_permission(other, 52)
    monkeypatch.setattr(public, "require_any_role", lambda *a: other)
    with pytest.raises(HTTPException):
        public._require_preview_access(
            request(), lab.cursor(), {"wine_id": 41, "winery_id": 11}
        )
    lab.execute("UPDATE studio_clients SET can_edit=false")
    assert not access.get_label_permission(studio, 51).can_media
    lab.execute("UPDATE label_collaborators SET active=false")
    with pytest.raises(HTTPException):
        access.require_wine_access(studio, 41)
    urls.profile(1, 7, {}, "CARD")
    assert lab.execute("SELECT org FROM shield_rate").fetchone()["org"] == -1
    lab.execute(
        "INSERT INTO shield_rate(actor,org,operation) SELECT 7,-1,'CARD' FROM generate_series(1,49)"
    )
    with pytest.raises(HTTPException):
        urls.profile(1, 8, {}, "CARD")
    urls.profile(2, 8, {}, "CARD")


def test_wine_review(lab, monkeypatch):
    import re

    from qrfacile_app.shield import admin

    monkeypatch.setattr(public, "_pick_first_col", lambda *a: "name")
    monkeypatch.setattr(admin, "require_any_role", lambda req, roles: {"id": 9})
    monkeypatch.setattr(admin, "require_csrf", lambda req, token: None)
    monkeypatch.setattr(admin, "csrf_input", lambda req: "")
    monkeypatch.setattr(
        admin.admin_otp, "accept", lambda actor, code: actor == 9 and code == "TEST_OK"
    )
    r = admin.wine_review(request(), "QA", "test", "", "")
    assert r.body.count(b"<iframe sandbox") == 2
    fp = re.search(rb'name="fingerprint" value="([a-f0-9]{64})"', r.body)[1].decode()
    with pytest.raises(HTTPException) as denied:
        admin.wine_review(request(), "QA", "test", fp, "")
    assert denied.value.status_code == 403
    assert admin.wine_review(request(), "QA", "test", fp, "TEST_OK").status_code == 303
    event = lab.execute("SELECT actor,qr,tenant,reason FROM shield_events").fetchone()
    assert event == {"actor": 9, "qr": 31, "tenant": 1, "reason": "WINE_APPROVED"}
