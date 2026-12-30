"""SEC-001. PostgreSQL temporary tables and an isolated upload directory."""
from contextlib import nullcontext
from importlib import import_module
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


def tenant_modules(names):
    # Load all routers before replacing db.pg. Otherwise modules imported later
    # retain the temporary connection even after monkeypatch restores db.pg.
    # Include shield.urls too, loaded lazily by the external QR form.
    return {name: import_module("qrfacile_app." + name) for name in names.split()}


MODULES = (gs1_ui, premium_ui, recycling_validation_ui, wine_compliance_ui,
           wine_images_ui, wine_master_ui)
CASES = [
    ("GET", "new-wine", "view"),
    ("GET", "new-wine-master", "view"),
    ("GET", "wine/71/images", "view"),
    ("POST", "wine/71/images/upload", "edit"),
    ("POST", "wine/71/images/delete", "edit"),
    ("GET", "wine/71/compliance", "view"),
    ("POST", "wine/71/compliance/add-ingredient", "edit"),
    ("POST", "wine/71/compliance/add-allergen", "edit"),
    ("POST", "wine/71/compliance/move-ingredient", "edit"),
    ("POST", "wine/71/compliance/remove-ingredient", "edit"),
    ("POST", "wine/71/compliance/remove-allergen", "edit"),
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
CREATE TEMP TABLE invites(id int, inviter_user_id int, created_at timestamptz);
INSERT INTO invites VALUES (101,1,now());
CREATE TEMP TABLE orders(id int, user_id int, paypal_order_id text);
INSERT INTO orders VALUES (201,1,'synthetic');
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
ALTER TABLE qr_items ADD owner_user_id int DEFAULT 1, ADD public_path text, ADD payload jsonb,
    ADD qr_type text DEFAULT 'cantina', ADD status text DEFAULT 'bozza';
INSERT INTO qr_items(id,slug,qr_type) VALUES (62,'external','external');
ALTER TABLE qr_wines ADD updated_at bigint;
ALTER TABLE studio_clients ADD id serial;
CREATE TEMP TABLE wine_labels(id int,wine_id int,winery_id int,qr_item_id int,label_type text,
    language text,public_enabled bool,updated_at bigint,created_by_user_id int,lot_override text,title_override text);
INSERT INTO wine_labels VALUES (91,71,11,61,'front','it',false,0,1,null,null);
"""


@pytest.fixture
def tenants(local_test_database_url, tmp_path, monkeypatch):
    app = FastAPI()
    app.state.gs1_print = True

    @app.middleware("http")
    async def verify_dispatch(request, call_next):
        response = await call_next(request)
        assert request.scope.get("endpoint"), request.url.path
        return response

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
    data = dict(ingredient_id=1, direction="up", winery_id=11, wine_id=71, wine_master_id=81, volume_ml=750,
                order_id=201, token=str(201), recipient_email="test@example.invalid", invite_type="label",
                lot="TEST", lots="TEST", label_id=91, ids="91", slug="synthetic", sc_id=1,
                management_value="self", studio_user_id=3, preset="view", width=75, height=35,
                dpi=203, target_url="https://example.org/", to_email="test@example.invalid", name="Test", kind="front", payload="[]", signature="invalid")
    if path.endswith("?foreign-master"):
        data["winery_id"] = 22
    if path.endswith("?tab=images"):
        data["tab"] = "images"
    if path.endswith("?invite"):
        data["management_value"] = "invite"
    if method == "GET":
        return client.get(path if path.startswith("/") else "/app/" + path, params=data)
    buf = BytesIO()
    Image.new("RGB", (80, 80)).save(buf, "PNG")
    files = {}
    if path.endswith(("/upload", "/import", "/image", "/controlla")):
        key = "image" if path.endswith(("/upload", "/image")) else "file"
        files[key] = ("test.png", buf.getvalue(), "image/png")
    token = csrf_core.csrf_token_for_request(Request({"type": "http", "headers": []}))
    if path.endswith("/export/send"):
        return client.post(path if path.startswith("/") else "/app/" + path, json={}, headers={"x-csrf-token": token})
    return client.post(path if path.startswith("/") else "/app/" + path, data=data, files=files, headers={"x-csrf-token": token})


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
        assert response.status_code == 200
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


OTHER_GET = """
/paypal/return /paypal/cancel new-label bulk/clone labels/export-zip labels/search labels/printpack.pdf print/send export/71
wine/71 wine/71?tab=images wine/71/access-center wine/71/compliance-report
wine/71/compliance-replays wine/71/compliance-advisor wine/71/review wine/71/complete
wine/71/export wine/71/export/preview.png wine/71/export/file wine/71/export/zip
wine/71/stampa wine/71/stampa/file wine/71/retro wine/71/retro/anteprima.svg wine/71/retro/bozza.pdf
/api/wines/71/access /api/wines/71/compliance-advice /api/wines/71/compliance-report
/api/wines/71/compliance-replays /api/compliance-replays/abc /api/compliance-replays/abc/verify
/api/compliance-replays/abc/download /api/compliance-replays/compare/abc/xyz compliance-replays/abc
label/91 label/91/acl label/91/compliance label/91/history label/91/image
external/62 external/62/qr.png
""".split()
OTHER_POST = """
invitations invitations/101/revoke invitations/101/resend invitations/101/access/revoke
new-wine?foreign-master set-winery bulk/clone print/send wine/71/management/set
wine/71/publish wine/71/unpublish wine/71/request-publish-override
wine/71/compliance-replays /api/wines/71/compliance-replays wine/71/export/send
wine/71/stampa/profilo wine/71/stampa/controlla label/91/image label/91/acl/assign
label/91/acl/clear label/91/rollback/1 label/91/management/set label/91/management/set?invite settings/studios/set settings/studios/revoke
external/62/target
""".split()


@pytest.mark.parametrize("method,path", [("GET", p) for p in OTHER_GET] + [("POST", p) for p in OTHER_POST])
def test_foreign_resources(tenants, monkeypatch, method, path):
    client, snapshot, db = tenants
    monkeypatch.setattr(auth_core, "get_current_user", lambda request: dict(id=2, role="winery"))
    modules = """
        db shield.urls services.invitations invitations_ui paypal_ui
        services.collaboration_access services.collaboration_management
        collaboration_access_ui collaboration_management_ui context_ui secure_publish_ui external_qr_ui
        export_compat export_qr_ui label_acl_ui label_compliance_ui label_history_ui label_hub_ui
        label_media_ui labels_search bulk_tools send_print wine_compliance_engine_ui
        wine_compliance_advisor_ui wine_compliance_replay_ui wine_flow_ui wine_hub_ui retro_ui
    """
    for name, mod in tenant_modules(modules).items():
        if hasattr(mod, "pg"):
            monkeypatch.setattr(mod, "pg", lambda: nullcontext(db))
        if hasattr(mod, "router"):
            client.app.include_router(mod.router)
        if name == "wine_compliance_replay_ui":
            monkeypatch.setattr(mod, "get_replay", lambda key: {"wine_id": 71})
    before = snapshot()
    response = exercise(client, method, path)
    assert snapshot() == before
    assert response.status_code in (403, 404)
    assert response.json().get("detail") != "Not Found"


def test_other_private_modules(tenants, monkeypatch):
    """The owner is a user in these modules. Enable features without bypassing ownership."""
    import secrets

    from qrfacile_app import business_card_ui, marketing_ui, ai_studio
    from qrfacile_app.modules import switches

    client, snapshot, db = tenants
    monkeypatch.setattr(auth_core, "get_current_user", lambda request: dict(id=2, role="winery", email_verified=1))
    monkeypatch.setenv("CSRF_SECRET", secrets.token_hex(32))
    from qrfacile_app.modules.link import app_ui as links
    monkeypatch.setattr(links, "_accepted", lambda cur, user: True)
    monkeypatch.setattr(switches, "is_enabled", lambda *args: True)
    monkeypatch.setattr(switches, "migration_applied", lambda: True)
    monkeypatch.setattr(switches, "require_module", lambda *args: None)
    monkeypatch.setattr(ai_studio, "guard", lambda key: None)
    monkeypatch.setattr(business_card_ui, "guard", lambda: None)
    monkeypatch.setattr(business_card_ui, "customers", lambda: True)
    monkeypatch.setattr(marketing_ui, "enabled", lambda: True)
    slug = "a" * 24
    db.execute("""
        ALTER TABLE wineries ADD logo_path text;
        ALTER TABLE qr_wines ADD alcohol text, ADD volume_ml int;
        ALTER TABLE qr_items ADD title text, ADD module text, ADD winery_id int;
        CREATE TEMP TABLE users(id int,email text,email_verified int);
        INSERT INTO users VALUES (2,'b@example.invalid',1);
        ALTER TABLE users ADD role text DEFAULT 'winery';
        ALTER TABLE invites ADD winery_id int DEFAULT 11, ADD token_hash text DEFAULT 'synthetic';
        CREATE TEMP TABLE ai_studio_assets(owner_id int,digest text,webp bytea);
        INSERT INTO ai_studio_assets VALUES (1,repeat('a',64),null);
        CREATE TEMP TABLE business_cards(slug text,owner_user_id int,editor_user_id int);
        CREATE TEMP TABLE marketing_campaigns(slug text,owner_id int);
    """)
    db.execute("INSERT INTO business_cards VALUES (%s,1,null)", (slug,))
    db.execute("INSERT INTO marketing_campaigns VALUES (%s,1)", (slug,))
    modules = """
        db public business_card_ui marketing_ui smartcard_ui ai_studio studio_area
        services.invitation_management invitation_management_ui modules.warehouse.internal_qr
        modules.private_editor modules.publication
        modules.qr_files modules.link.app_ui modules.menu.qr_workflow modules.quiz.qr_workflow
        modules.events.qr_workflow modules.events.attendance modules.warehouse.qr_workflow
        modules.warehouse.stock
    """
    for mod in tenant_modules(modules).values():
        if hasattr(mod, "pg"):
            monkeypatch.setattr(mod, "pg", lambda: nullcontext(db))
        if hasattr(mod, "router"):
            client.app.include_router(mod.router)
    routes = {
        "/app/ai/media/" + "a"*64: ([""], []),
        "/studio/winery/11": ([""], ["/recommended-pack"]),
        "/app/settings/studios/invites/synthetic": ([], ["/revoke", "/resend"]),
        "/app/warehouse/qr/" + slug: ([""], []),
        "/app/wine/71/preview": ([""], []),
        "/preview/synthetic": ([""], []),
        "/app/link/62": (["", "/preview", "/preview/logo", "/preview.pdf", "/preview/gallery",
                          "/preview/gallery/item.png", "/qr.png", "/wifi-qr.png"],
                         ["/content", "/stats", "/status"]),
        "/app/business-cards/" + slug: (["", "/colleague", "/preview", "/preview.vcf", "/qr.png",
                                         "/stampa.pdf", "/social", "/social/classic/kit.zip"], ["", "/delegate"]),
        "/app/marketing/" + slug: (["", "/stats", "/qr.png"], ["", "/status"]),
    }
    for i, module in enumerate(("menu", "quiz", "events", "warehouse"), 301):
        db.execute("INSERT INTO qr_items(id,slug,qr_type,module) VALUES (%s,%s,%s,%s)", (i,slug,module,module))
        gets = ["", "/preview", "/qr.png"]
        posts = ["", "/prepare" if module == "warehouse" else "/publish"]
        if module == "quiz":
            posts.append("/preview")
        if module in ("events", "warehouse"):
            suffix = "/stock" if module == "warehouse" else "/invites"
            gets.append(suffix)
            posts.append(suffix)
        routes[f"/app/{module}/{i}"] = gets, posts
    before = snapshot()
    token = csrf_core.csrf_token_for_request(Request({"type": "http", "headers": []}))
    for root, (gets, posts) in routes.items():
        for method, paths in (("GET", gets), ("POST", posts)):
            for suffix in paths:
                body = dict(csrf_token=token)
                if suffix == "/stock":
                    body.update(operation="a"*32, qty=1, direction="in", note="test")
                if suffix == "/invites":
                    body.update(count=1)
                if "/link/" in root:
                    body.update(status="bozza", level="none", type="link")
                if "/marketing/" in root:
                    body.update(revision=1, intent="pause")
                response = client.request(method, root + suffix, data=body if method == "POST" else None,
                                          headers={"x-csrf-token": token})
                assert response.status_code in (403, 404), (method, root, suffix, response.status_code)
                assert response.json().get("detail") != "Not found", (method, root, suffix)
                assert snapshot() == before


@pytest.mark.parametrize("mounted", [True, False])
def test_direct_asset_access(tenants, tmp_path, monkeypatch, mounted):
    from qrfacile_app import uploads_routes
    from qrfacile_app.services import collaboration_access, storage

    _, snapshot, db = tenants
    app = FastAPI()
    if mounted:
        app.mount("/uploads", uploads_routes.VersionedUploadStaticFiles(directory=tmp_path))
    else:
        app.include_router(uploads_routes.router)
    monkeypatch.setattr(storage, "get_uploads_dir", lambda: tmp_path)
    monkeypatch.setattr(collaboration_access, "pg", lambda: nullcontext(db))
    monkeypatch.setattr(uploads_routes, "pg", lambda: nullcontext(db), raising=False)
    db.execute("""
        CREATE TEMP TABLE label_collaborators(wine_label_id int, collaborator_user_id int,
            can_view bool, can_edit bool, can_media bool, can_export bool, active bool);
        INSERT INTO label_collaborators VALUES (91,3,true,false,false,false,true),
                                              (91,4,true,true,true,false,true);
    """)
    label = tmp_path / "labels/11/91/thumb.webp"
    label.parent.mkdir(parents=True)
    label.write_bytes(b"synthetic")
    db.execute("UPDATE wine_assets SET img_thumb='wine_assets/71/front/thumb.webp'")
    before = snapshot()
    with TestClient(app, follow_redirects=False) as http:
        for actor, expected in (("B", 403), ("A", 200), ("admin", 200), ("S", 200), ("C", 200)):
            uid, role = ACTORS[actor]
            monkeypatch.setattr(auth_core, "get_current_user", lambda request: dict(id=uid, role=role))
            for path in ("wine_assets/71/front/thumb.webp", "wine_assets/71/front/original.png",
                         "labels/11/91/thumb.webp"):
                for method in ("GET", "HEAD"):
                    res = http.request(method, "/uploads/" + path + "?v=1")
                    assert res.status_code == expected
                    if expected == 200:
                        assert "no-store" in res.headers["cache-control"]
        assert snapshot() == before
        db.execute("UPDATE studio_clients SET can_view=false WHERE studio_user_id=4")
        assert http.get("/uploads/wine_assets/71/front/thumb.webp").status_code == 403
        assert http.get("/uploads/labels/11/91/thumb.webp").status_code == 403
        db.execute("UPDATE qr_items SET status='attiva' WHERE id=61")
        monkeypatch.setattr(auth_core, "get_current_user", lambda request: dict(id=2, role="winery"))
        assert http.get("/uploads/wine_assets/71/front/thumb.webp").status_code == 200
        assert http.get("/uploads/wine_assets/71/front/original.png").status_code == 403
