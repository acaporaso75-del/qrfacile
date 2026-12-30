"""SEC-001 HTTP authorization contracts. Stop at the first protected operation."""

import csv
import secrets
import sys
from contextlib import nullcontext
from importlib import import_module
from pathlib import Path
from types import SimpleNamespace

import psycopg
import pytest
from fastapi import FastAPI, HTTPException, Request
from fastapi.testclient import TestClient
from psycopg.rows import dict_row
from test_tenant_isolation import DDL

from qrfacile_app import (
    ai_bindings,
    ai_studio,
    ai_trial,
    auth_core,
    business_card_ui,
    csrf_core,
    gs1_ui,
    invitations_ui,
    marketing_ui,
    module_plan_ui,
    paypal_ui,
    retro_ui,
    smartcard_ui,
)
from qrfacile_app.modules import abuse_ui, switches
from qrfacile_app.modules.drafts import ModuleDrafts
from qrfacile_app.modules.link import app_ui as links
from qrfacile_app.services import invitations

with Path(__file__).with_name("tenant_permissions.tsv").open() as stream:
    CASES = list(csv.DictReader(stream, delimiter="\t"))
ROLES = {
    "A": "winery",
    "B": "winery",
    "S": "studio",
    "C": "collaborator",
    "D": "admin",
    "U": "business",
}
SLUG = "a" * 24
EXTRA = """
ALTER TABLE wineries ADD logo_path text;
ALTER TABLE qr_wines ADD alcohol text, ADD volume_ml int;
ALTER TABLE qr_items ADD title text, ADD module text, ADD winery_id int;
UPDATE qr_items SET module='link', status='attiva', payload='{"type":"minipage"}' WHERE id=62;
UPDATE wine_assets SET img_thumb='wine_assets/71/front/thumb.webp';
ALTER TABLE studio_clients ADD recommended_pack text, ADD created_at bigint;
CREATE TEMP TABLE users(id int,email text,email_verified int, role text, admin_active_winery_id int DEFAULT 11);
ALTER TABLE invites ADD winery_id int DEFAULT 11, ADD token_hash text, ADD invitee_email text DEFAULT 's@example.invalid',
 ADD status text DEFAULT 'pending', ADD expires_at timestamptz DEFAULT now()+interval '1 day',
 ADD invite_type text DEFAULT 'studio', ADD target_role text DEFAULT 'studio', ADD permissions_json jsonb DEFAULT '{}';
CREATE TEMP TABLE studio_invites(token_hash text,winery_id int,studio_email text,can_view bool,can_edit bool,can_create bool,
 created_at timestamptz,expires_at bigint,used_at timestamptz,revoked_at timestamptz,status text);
ALTER TABLE orders ADD status text DEFAULT 'pending', ADD paid_at bigint, ADD paypal_capture_requested_at bigint, ADD payment_environment text;
CREATE TEMP TABLE label_collaborators(wine_label_id int, collaborator_user_id int,
 can_view bool, can_edit bool, can_media bool, can_export bool, active bool);
INSERT INTO label_collaborators VALUES (91,3,true,false,false,false,true),(91,4,true,true,true,true,true);
CREATE TEMP TABLE ai_studio_assets(owner_id int,digest text,webp bytea);
INSERT INTO ai_studio_assets VALUES (1,repeat('a',64),'dGVzdA==');
CREATE TEMP TABLE ai_studio_designs(id int,owner_id int,module text,action text,prompt jsonb,selected int);
INSERT INTO ai_studio_designs VALUES (1,1,'link','approve_preview','{"title":"Test"}',0);
CREATE TEMP TABLE ai_studio_trials(module text,slug text,design_id int,owner_id int,active bool);
INSERT INTO ai_studio_trials VALUES ('link',repeat('a',24),1,1,true);
CREATE TEMP TABLE business_cards(slug text,owner_user_id int,editor_user_id int,published jsonb,suspended_at bigint);
CREATE TEMP TABLE marketing_campaigns(slug text,owner_id int,published jsonb,paused bool);
INSERT INTO business_cards VALUES (repeat('a',24),1,null,null,null);
INSERT INTO marketing_campaigns VALUES (repeat('a',24),1,null,false);
ALTER TABLE ai_studio_designs ADD proposals jsonb DEFAULT '[]', ADD model text DEFAULT 'test';
CREATE TEMP TABLE ai_page_bindings(owner_id int,design_id int,module text,slug text);
INSERT INTO ai_page_bindings VALUES (1,1,'link','external');
CREATE TEMP TABLE abuse_reports(qr_item_id int,reason text,details text,created_at timestamptz DEFAULT now());
CREATE TEMP TABLE studios(user_id int,company_name text);
CREATE TEMP TABLE login_failures(identity_hash text,client_ip text,created_at bigint);
ALTER TABLE users ADD pass_hash text, ADD email_verification_required int;
CREATE TEMP TABLE legacy_pages(slug text,title text,content_html text,source_url text,active bool);
CREATE TEMP TABLE email_verification_tokens(id int,user_id int,token_hash text,expires_at bigint,used_at bigint,revoked_at bigint);
CREATE TEMP TABLE wine_gs1_lots(wine_id int,gtin text,lot text);
INSERT INTO wine_gs1_lots VALUES (71,'09506000134352','TEST');
"""


def seed(db, raw):
    db.execute("SET search_path TO pg_temp")
    db.execute(DDL + EXTRA)
    db.execute("UPDATE orders SET payment_environment=%s", (paypal_ui.PAYPAL_MODE,))
    db.execute("UPDATE invites SET token_hash=%s", (invitations.token_hash(raw),))
    db.execute("""INSERT INTO studio_invites SELECT token_hash,11,invitee_email,true,false,false,
                  now(),extract(epoch from expires_at)::bigint,null,null,status FROM invites""")
    for uid, (actor, role) in enumerate(ROLES.items(), 1):
        db.execute(
            "INSERT INTO users VALUES (%s,%s,1,%s,11)",
            (uid, actor.lower() + "@example.invalid", role),
        )
    for i, key in enumerate(("menu", "quiz", "events", "warehouse"), 301):
        db.execute(
            """INSERT INTO qr_items(id,slug,qr_type,module,status,payload)
                      VALUES (%s,%s,%s,%s,'attiva','{}')""",
            (i, SLUG, key, key),
        )


def passed():
    raise HTTPException(200, "SEC-001 checkpoint")


def install(mp, state, db, folder):
    original = auth_core.require_any_role

    def identity(request):
        if state.actor == "-":
            auth_core._redirect_login(request)
        if state.policy == "session":
            passed()
        return {
            "id": list(ROLES).index(state.actor) + 1,
            "role": ROLES[state.actor],
            "email": state.actor.lower() + "@example.invalid",
            "email_verified": 1,
            "admin_active_winery_id": 11,
        }

    def gate(request, roles, **kw):
        user = original(request, roles, **kw)
        if state.policy == "role":
            passed()
        if (
            state.policy in {"view", "edit", "create"}
            and kw.get("winery_id") is not None
        ):
            assert kw == {"winery_id": 11, "need": state.policy}
            passed()
        return user

    def hook(obj, name, policies, *, before=False, truth=False):
        func = getattr(obj, name)

        def wrapper(*args, **kwargs):
            active = state.policy in policies.split()
            if active and state.policy.startswith("assigned-"):
                assert args[1:] == (71, state.policy.removeprefix("assigned-"))
            if active and state.policy == "rollback":
                assert args[1:] == (91, "edit")
            if active and before:
                passed()
            value = func(*args, **kwargs)
            if active and state.policy == "account":
                winery = value["id"] if isinstance(value, dict) else value
                assert winery == (22 if state.actor == "B" else 11)
            if active and (not truth or value):
                passed()
            return value

        mp.setattr(obj, name, wrapper)

    from qrfacile_app import (
        invitation_management_ui,
        winery_logo_ui,
        winery_settings_ui,
    )

    # A supplied winery_id must not change the account selected by these handlers.
    hook(winery_logo_ui, "_resolve_winery", "account")
    hook(invitation_management_ui, "_winery_id", "account")
    hook(winery_settings_ui, "_get_winery_id_for_user", "account")
    load_rows = winery_settings_ui._load_rows

    def settings_rows(cur, winery_id, role):
        if state.policy == "account" and role == "admin":
            assert winery_id is None
            passed()
        return load_rows(cur, winery_id, role)

    mp.setattr(winery_settings_ui, "_load_rows", settings_rows)
    mp.setenv("CSRF_SECRET", secrets.token_hex(32))
    mp.setattr(
        import_module("qrfacile_app.external_qr_ui"), "is_enabled", lambda *a: False
    )
    mp.setattr(links, "_accepted", lambda *a: True)
    for obj, name in [
        (switches, "is_enabled"),
        (switches, "migration_applied"),
        (business_card_ui, "customers"),
        (marketing_ui, "enabled"),
        (module_plan_ui, "enabled"),
        (ai_bindings, "available"),
    ]:
        mp.setattr(obj, name, lambda *a: True)
    mp.setattr(smartcard_ui.trial, "enabled", lambda: True)
    mp.setattr(
        import_module("qrfacile_app.modules.link.register_ui"),
        "is_enabled",
        lambda *a: True,
    )
    mp.setattr(ai_studio, "demo_styles", lambda *a: [])
    hook(ai_studio, "save", "design", before=True)
    hook(
        import_module("qrfacile_app.modules.warehouse.stock"),
        "item",
        "draft",
        truth=True,
    )
    mp.setattr(ai_trial, "production", lambda: False)
    for obj in [business_card_ui, ai_studio]:
        mp.setattr(obj, "guard", lambda *a: None)
    mp.setattr(switches, "require_module", lambda *a: None)
    mp.setattr(invitations_ui, "_resume_id", lambda *a: 101)
    from qrfacile_app import wine_compliance_replay_ui

    mp.setattr(wine_compliance_replay_ui, "get_replay", lambda *a: {"wine_id": 71})
    for name in (
        "get",
        "get_for_publication",
        "get_published",
        "get_published_by_slug",
    ):
        hook(ModuleDrafts, name, "draft", truth=True)
    # Patch aliases already imported by the handlers, including optional routers.
    for mod in list(sys.modules.values()):
        if not getattr(mod, "__name__", "").startswith("qrfacile_app."):
            continue
        for name, value in list(vars(mod).items()):
            if value is original:
                mp.setattr(mod, name, gate)
            elif name == "get_current_user":
                mp.setattr(mod, name, identity)
            elif name == "pg":
                mp.setattr(mod, name, lambda: nullcontext(db))
            elif name == "get_uploads_dir":
                mp.setattr(mod, name, lambda: folder)
            elif name in AFTER:
                hook(
                    mod,
                    name,
                    AFTER[name],
                    truth=name
                    in {
                        "_is_admin",
                        "_owned",
                        "owned",
                        "card_row",
                    },
                )
            elif name in BEFORE:
                hook(mod, name, BEFORE[name], before=True)


AFTER = {
    "_is_admin": "payout",
    "require_wine_access": "wine publish",
    "_require_export_access": "export",
    "_require_preview_access": "preview",
    "require_label_permission": "label media rollback",
    "_require_email_access": "mail",
    "require_studio_wine_assignment": "assigned-view assigned-edit",
    "_load_label_for_owner": "manage",
    "_owned": "link",
    "_owned_external": "external",
    "owned": "campaign",
    "card_row": "card",
}
BEFORE = {
    "_connected_studios_for_label": "label",
    "_load_connected_studios": "label",
    "_load_current_collabs": "label",
    "_wine_assets": "hub",
    "_publication_missing_fields": "override",
    "_safe_return_to": "manage",
    "_set_qr_status": "manage",
    "_check_payment_environment": "order",
    "_valid_email": "send",
    "display": "trial",
    "_connected_studios": "select",
}


WRITE_BOUNDARIES = {
    "invite": ("update invites ", "update invitation_grants "),
    "recipient": ("update invites ", "insert into studio_clients "),
    "manage": ("update label_collaborators ", "update studio_clients "),
    "profile": ("insert into winery_print_profiles",),
    "recommend": ("update studio_clients ",),
}


class Cursor(psycopg.Cursor):
    def execute(self, query, params=None, **kw):
        statement = " ".join(str(query).lower().split())
        if statement.startswith(WRITE_BOUNDARIES.get(self.connection.policy, ())):
            passed()
        return super().execute(query, params, **kw)


class Connection(psycopg.Connection):
    policy = None

    # A handler cannot commit the fixture. Snapshots still see pending writes.
    def commit(self):
        if not self.policy:
            super().commit()

    def execute(self, query, params=None, **kw):
        return self.cursor(row_factory=dict_row).execute(query, params, **kw)


@pytest.fixture(scope="module")
def matrix(local_test_database_url, tmp_path_factory):
    from qrfacile_app import main

    app = FastAPI()
    app.state.gs1_print = True
    app.state.app_base_url = "http://testserver"
    for mod in (ai_studio, ai_trial, gs1_ui, retro_ui, module_plan_ui):
        app.include_router(mod.router)
    app.include_router(main.app.router)

    @app.middleware("http")
    async def verify_dispatch(request, call_next):
        response = await call_next(request)
        actual = request.scope["route"].path_format
        if (
            state.path == "/app/invite/studio/accept/{token}"
            and request.method == "GET"
        ):
            assert actual == "/app/invite/{invite_type}/accept/{token}"
        else:
            assert actual == state.path, actual
        return response

    folder = tmp_path_factory.mktemp("matrix")
    asset = folder / "wine_assets/71/front/thumb.webp"
    asset.parent.mkdir(parents=True)
    asset.write_bytes(b"synthetic")
    state = SimpleNamespace(raw=secrets.token_urlsafe(32))
    with (
        Connection.connect(local_test_database_url, autocommit=True) as db,
        pytest.MonkeyPatch.context() as mp,
    ):
        db.cursor_factory = Cursor
        seed(db, state.raw)
        install(mp, state, db, folder)
        mp.setattr(
            ai_studio,
            "lock",
            lambda *a: (None, {"selected": 0, "prompt": {"guided": True}}),
        )
        tables = db.execute(
            "SELECT relname FROM pg_class WHERE relnamespace=pg_my_temp_schema() AND relkind='r'"
        ).fetchall()
        query = "SELECT " + ",".join(
            f'(SELECT jsonb_agg(t ORDER BY ctid) FROM "{r["relname"]}" t) AS "{r["relname"]}"'
            for r in tables
        )

        def snapshot():
            return db.execute(query).fetchone(), {
                p: p.read_bytes() for p in folder.rglob("*") if p.is_file()
            }

        with TestClient(app, follow_redirects=False) as client:
            yield state, client, db, snapshot


def dispatch(client, state, case):
    path = case["path"]
    req = Request({"type": "http", "headers": []})
    csrf = csrf_core.csrf_token_for_request(req)
    key = path.split("/")[2] if path.startswith("/app/") else ""
    fields = {
        "winery_id": 11,
        "wine_id": 71,
        "label_id": 91,
        "qr_id": 62,
        "order_id": 201,
        "invite_id": 101,
        "digest": "a" * 64,
        "token": state.raw,
        "token_hash": invitations.token_hash(state.raw),
        "invite_type": "label",
        "key": "link",
        "slug": "synthetic" if path.startswith("/preview") else SLUG,
        "legacy_slug": SLUG,
        "gtin": "09506000134352",
        "lot": "TEST",
        "style": "classic",
        "file": "kit.zip",
        "path": "wine_assets/71/front/thumb.webp",
        "name": "item.png",
        "kind": "png",
        "fmt": "png",
        "draft_id": {"menu": 301, "quiz": 302, "events": 303, "warehouse": 304}.get(
            key
        ),
    }
    from collections import defaultdict

    url = path.format_map(defaultdict(lambda: 1, fields))
    data = {
        "winery_id": 11,
        "wine_id": 71,
        "wine_master_id": 81,
        "ingredient_id": 1,
        "direction": "up",
        "volume_ml": 750,
        "order_id": 201,
        "token": "synthetic",
        "recipient_email": "test@example.invalid",
        "invite_type": "label",
        "lot": "TEST",
        "lots": "TEST",
        "label_id": 91,
        "ids": "91",
        "slug": "external" if key == "ai" else "synthetic",
        "sc_id": 1,
        "management_value": "self",
        "studio_user_id": 3,
        "preset": "view",
        "width": 75,
        "height": 35,
        "dpi": 203,
        "target_url": "https://example.org/",
        "to_email": "test@example.invalid",
        "name": "Test",
        "kind": "front",
        "payload": "[]",
        "signature": paypal_ui._cancel_signature(req, 201),
        "csrf_token": csrf,
        "decision": "reject",
        "target_user_id": 1,
        "credit_type": "wine",
        "delta": 1,
        "attempt": 1,
        "enabled": 1,
        "version": 1,
        "choice": 1,
        "previous": 1,
        "value": 1,
        "intent": "restore" if path.endswith("review") else "remove",
        "email": "invalid@example.invalid",
        "password": state.raw,
        "password_confirm": secrets.token_urlsafe(12),
        "studio_email": "s@example.invalid",
        "winery_email": "a@example.invalid",
        "status": "bozza",
        "level": "none",
        "type": "link",
    }
    for field in [
        "system_key",
        "description",
        "provider",
        "model",
        "intended_purpose",
        "human_oversight_procedure",
        "result",
        "resolution",
        "notes",
        "company",
        "brief",
        "title",
        "left1",
        "right1",
        "left2",
        "right2",
        "color",
        "pack",
        "sku",
        "mode",
        "vat",
        "billing_address",
        "city",
        "billing_cap",
        "province",
        "business_name",
        "company_name",
        "sdi",
        "contact_name",
        "contact_phone",
        "iban",
        "beneficiary",
    ]:
        data[field] = "test"
    if case["method"] != "POST":
        return client.request(
            case["method"],
            url,
            params={
                k: data[k]
                for k in (
                    "winery_id",
                    "wine_id",
                    "label_id",
                    "ids",
                    "slug",
                    "order_id",
                    "token",
                    "signature",
                )
            }
            if case["policy"] != "public"
            else {},
        )
    if key in {"events", "warehouse", "quiz", "menu"}:
        data = {"csrf_token": csrf}
        if path.endswith("/stock"):
            data.update(operation="a" * 32, qty=1, direction="in", note="test")
        if path.endswith("/invites"):
            data.update(count=1)
    if path.endswith("/settings/fiscal"):
        data.update(
            vat="12345678903",
            billing_cap="00000",
            province="RM",
            sdi="0000000",
            billing_country="IT",
        )
    if path == "/a/{slug}/confirm":
        data = {"invite": "x" * 22}
    if path == "/segnala/{slug}":
        data = {"reason": next(iter(abuse_ui.REASONS))}
    if key == "marketing":
        data = {"csrf_token": csrf, "revision": 1, "intent": "pause"}
    headers = {"x-csrf-token": csrf, "origin": "http://testserver"}
    if path.endswith(("/export/send", "/webhook")):
        return client.post(
            url, json={"to_email": "test@example.invalid"}, headers=headers
        )
    files = {}
    if path.endswith(("/upload", "/image", "/import", "/controlla", "/logo")):
        field = (
            "logo"
            if path.endswith("/logo")
            else "image"
            if path.endswith(("/upload", "/image"))
            else "file"
        )
        files[field] = ("test.png", b"synthetic", "image/png")
    return client.post(url, data=data, files=files, headers=headers)


@pytest.mark.parametrize("actor", [*ROLES, "-"])
@pytest.mark.parametrize(
    "case",
    CASES,
    ids=[f"{i}-{c['method']}-{c['path']}" for i, c in enumerate(CASES, 1)],
)
def test_permissions(matrix, case, actor):
    state, client, db, snapshot = matrix
    state.actor, state.policy = actor, case["policy"]
    state.path = case["path"]
    client.cookies.clear()
    with db.transaction(force_rollback=True):
        db.policy = None
        if state.policy == "public":
            db.execute("UPDATE qr_items SET status='bozza' WHERE id>=301")
            db.execute(
                "UPDATE qr_items SET slug=%s,status='bozza' WHERE id=62", (SLUG,)
            )
        if "{invite_type}" in case["path"]:
            db.execute("UPDATE invites SET invite_type='label'")
        if "/access/revoke" in case["path"]:
            db.execute("UPDATE invites SET status='accepted'")
        if state.policy == "profile":
            db.execute("UPDATE qr_items SET status='attiva' WHERE id=61")
        if state.policy == "draft" and not any(
            x in case["path"] for x in ("stock", "invites", "/qr")
        ):
            db.execute("UPDATE qr_items SET status='bozza' WHERE id>=301")
        before = snapshot()
        db.policy = state.policy
        response = dispatch(client, state, case)
        code = response.status_code
        allowed = actor in case["allowed"]
        if not allowed:
            assert before == snapshot()
        path = case["path"]
        if state.policy == "public":
            if path == "/e/{slug}":
                assert response.headers["location"] == "/d/" + SLUG
            if case["method"] == "POST" and path == "/segnala/{slug}":
                assert db.execute(
                    "SELECT qr_item_id FROM abuse_reports"
                ).fetchall() == [{"qr_item_id": 62}]
            elif path != "/login":
                assert snapshot() == before
            if path == "/app/invite/studio/accept/{token}":
                from qrfacile_app import invitation_acceptance_ui

                legacy = FastAPI()
                legacy.include_router(invitation_acceptance_ui.router)
                with TestClient(legacy, follow_redirects=False) as http:
                    landing = dispatch(http, state, case)
                    assert (
                        landing.status_code == 200
                        and "Invito a collaborare" in landing.text
                    )
                assert snapshot() == before
            assert code == public_status(case), (
                code,
                response.headers.get("location", "")[:28],
            )
        elif allowed and (
            state.policy in {"asset", "upload", "client", "search"}
            or path in ("/app/external/{qr_id}",)
            or (state.policy == "clone" and case["method"] == "GET")
        ):
            assert code == 200
            if state.policy == "asset":
                assert response.content == b"test"
            if state.policy == "upload" and case["method"] == "GET":
                assert response.content == b"synthetic"
        elif allowed and state.policy == "clone":
            # Copy suspended: who passes the access checks is told so and nothing changes.
            assert code == 409 and "sospesa" in response.json()["detail"]
            assert snapshot() == before
        elif allowed and path == "/app/set-winery":
            assert code == 303 and response.headers["location"] == "/app/dashboard"
            assert response.cookies["active_winery_id"] == "11"
        elif state.policy == "binding" and allowed:
            assert (
                code == 303
                and not db.execute("SELECT * FROM ai_page_bindings").fetchone()
            )
        elif state.policy == "upload" and actor == "-":
            assert code == 403
        elif state.policy == "recommend" and actor == "D":
            assert code == 303 and response.headers["location"].startswith(
                "/studio/winery/11?err="
            )
        elif state.policy == "cancel" and actor != "-":
            assert code == 303
            assert (
                db.execute("SELECT status FROM orders").fetchone()["status"]
                == "cancelled"
            ) == allowed
        elif allowed:
            assert (
                code == 200 and response.content == b'{"detail":"SEC-001 checkpoint"}'
            ), (code, response.headers.get("location", "")[:28])
        elif actor == "-":
            assert code == 303 and response.headers["location"].startswith("/login")
        else:
            assert code in (403, 404), (code, response.headers.get("location", "")[:28])


def public_status(case):
    path = case["path"]
    if path == "/e/{slug}":
        return 301
    if path in {"/admin/set-winery", "/app/settings/studios"}:
        return 303
    if case["method"] == "POST":
        return {
            "/a/{slug}/confirm": 404,
            "/logout": 303,
            "/paypal/webhook": 400,
            "/register-business": 303,
            "/register-studio": 303,
            "/register-winery": 303,
            "/q/{slug}": 404,
        }.get(path, 200)
    if path.startswith(
        (
            "/01/",
            "/a/",
            "/c/",
            "/d/",
            "/e/",
            "/m/",
            "/q/",
            "/r/",
            "/verify-email/",
            "/{legacy_slug}",
        )
    ):
        return 404
    return 200


@pytest.mark.filterwarnings("ignore:Duplicate Operation ID:UserWarning")
def test_inventory(matrix):
    app = matrix[1].app
    spec = {
        (method.upper(), path)
        for path, ops in app.openapi()["paths"].items()
        for method, op in ops.items()
        if method != "get" or op.get("parameters") or "{" in path
    }
    doc = Path(__file__).parents[1] / "docs/security/tenant-routes-inventory.md"
    inventory = {
        (method, path.strip("`"))
        for line in doc.read_text(encoding="utf-8").splitlines()
        if line.startswith(("GET |", "POST |", "HEAD |"))
        for method, path, *_ in [line.split(" | ")]
    }
    assert len(CASES) == len(spec) == 272
    assert spec == inventory == {(case["method"], case["path"]) for case in CASES}
