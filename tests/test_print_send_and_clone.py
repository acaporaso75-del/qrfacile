"""Invio alla tipografia, clonazione dei lotti e pagina di export su PostgreSQL vero.

L'SMTP e' sempre finto: nessun test di questo file puo' spedire un'email.
"""
from __future__ import annotations

import re
import secrets
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import quote, urlsplit
from uuid import uuid4

import psycopg
import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from psycopg import sql

from qrfacile_app import auth_core, bulk_tools, csrf_core, export_qr_ui, public, send_print
from qrfacile_app.services import transactional_email

ROOT = Path(__file__).resolve().parents[1]
OWNER, OTHER, STUDIO, ADMIN = (1, "winery"), (2, "winery"), (3, "studio"), (5, "admin")

DDL = """
CREATE TABLE users(id bigint PRIMARY KEY, email text, role text, admin_active_winery_id bigint);
INSERT INTO users VALUES (1,'a@example.invalid','winery',NULL),(2,'b@example.invalid','winery',NULL),
                         (3,'s@example.invalid','studio',NULL),(5,'d@example.invalid','admin',11);
CREATE TABLE wineries(id bigint PRIMARY KEY, owner_user_id bigint, name text, logo_path text);
INSERT INTO wineries VALUES (11,1,'Cantina A',NULL),(22,2,'Cantina B',NULL);
CREATE TABLE studio_clients(studio_user_id bigint, winery_id bigint, can_view bool, can_edit bool, can_create bool);
INSERT INTO studio_clients VALUES (3,11,true,true,true);
CREATE TABLE qr_items(id bigserial PRIMARY KEY, owner_user_id bigint, winery_id bigint, qr_type text, status text,
    slug text UNIQUE, title text, public_path text, has_back int, payload jsonb, created_at bigint, updated_at bigint);
INSERT INTO qr_items(id,owner_user_id,winery_id,qr_type,status,slug,public_path)
    VALUES (61,1,11,'cantina','attiva','originale','/e/originale');
CREATE TABLE qr_wines(id bigserial PRIMARY KEY, qr_item_id bigint UNIQUE REFERENCES qr_items(id), winery_id bigint,
    wine_name text, vintage text, lot text, alcohol text, volume_ml int, wine_master_id bigint,
    qr_duration_years int, expires_at bigint, created_at bigint, updated_at bigint);
INSERT INTO qr_wines(id,qr_item_id,winery_id,wine_name,vintage,lot,alcohol,volume_ml,wine_master_id,qr_duration_years)
    VALUES (71,61,11,'Rosso','2025','L1','13',750,81,10);
CREATE TABLE wine_labels(id bigserial PRIMARY KEY, wine_id bigint, winery_id bigint, qr_item_id bigint,
    label_type text, language text, lot_override text, title_override text, active bool, public_enabled bool,
    published_at bigint, created_at bigint, updated_at bigint, created_by_user_id bigint);
INSERT INTO wine_labels(id,wine_id,winery_id,qr_item_id,label_type,language,active,public_enabled)
    VALUES (91,71,11,61,'back','it',true,true);
CREATE TABLE label_collaborators(wine_label_id bigint, collaborator_user_id bigint, can_view bool, can_edit bool,
    can_media bool, can_export bool, active bool);
INSERT INTO label_collaborators VALUES (91,3,true,true,true,true,true);
CREATE TABLE wine_meta(wine_id bigint PRIMARY KEY, extra_ingredients text, story_text text, public_theme text, updated_at bigint);
INSERT INTO wine_meta VALUES (71,'uva','storia','minimal',1);
CREATE TABLE wine_nutrition(wine_id bigint PRIMARY KEY, energy_kj int, energy_kcal int, fat numeric, saturates numeric,
    carbs numeric, sugars numeric, protein numeric, salt numeric, updated_at bigint);
INSERT INTO wine_nutrition VALUES (71,310,75,0,0,1.5,0.5,0,0,1);
CREATE TABLE wine_ingredients(wine_id bigint, ingredient_id bigint);
INSERT INTO wine_ingredients VALUES (71,4),(71,5);
CREATE TABLE wine_allergens(wine_id bigint, allergen_id bigint, custom_text text);
INSERT INTO wine_allergens VALUES (71,7,NULL),(71,NULL,'solfiti');
CREATE TABLE wine_recycle_items(wine_id bigint, component text, code text, note text, updated_at bigint, product text, extra_code text);
INSERT INTO wine_recycle_items VALUES (71,'bottle','GL 71','',1,'Vetro verde','');
CREATE TABLE orders(id bigserial PRIMARY KEY);
CREATE TABLE credit_ledger(id bigserial PRIMARY KEY, user_id bigint NOT NULL, credit_type text NOT NULL,
    delta integer NOT NULL, reason text, ref_table text, ref_id bigint, created_at bigint NOT NULL);
CREATE VIEW available_credit_ledger AS SELECT * FROM credit_ledger;
CREATE VIEW credit_balance AS SELECT user_id,credit_type,COALESCE(SUM(delta),0) AS balance
    FROM available_credit_ledger GROUP BY user_id,credit_type;
CREATE TABLE audit_log(id bigserial PRIMARY KEY, user_id bigint, role text, action text, entity_type text,
    entity_id bigint, ip text, user_agent text, meta jsonb, created_at timestamptz DEFAULT now());
"""


@pytest.fixture(autouse=True)
def mailbox(monkeypatch):
    """Finto SMTP: raccoglie i messaggi e sostituisce entrambe le classi di smtplib."""
    box = SimpleNamespace(messages=[], error=None)

    class FakeSmtp:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def starttls(self, **kwargs):
            pass

        def login(self, *args):
            pass

        def send_message(self, message):
            if box.error:
                raise box.error
            box.messages.append(message)
            return {}

    monkeypatch.setattr(transactional_email.smtplib, "SMTP_SSL", FakeSmtp)
    monkeypatch.setattr(transactional_email.smtplib, "SMTP", FakeSmtp)
    for name in ("SMTP_USER", "SMTP_PASS"):
        monkeypatch.setenv(name, uuid4().hex)
    monkeypatch.setenv("SMTP_HOST", "smtp.example.invalid")
    monkeypatch.setenv("SMTP_FROM", "qrfacile@example.invalid")
    monkeypatch.setenv("SMTP_PORT", "465")
    return box


@pytest.fixture
def area(local_test_database_url, monkeypatch):
    schema = "print_test_" + uuid4().hex
    app = FastAPI()
    app.state.app_base_url = "https://qr.example.test"
    for module in (send_print, bulk_tools, export_qr_ui, public):
        app.include_router(module.router)
    actor = SimpleNamespace(value=OWNER)
    monkeypatch.setattr(auth_core, "get_current_user", lambda request: {
        "id": actor.value[0], "role": actor.value[1], "email": "prova@example.invalid"})
    monkeypatch.setenv("CSRF_SECRET", secrets.token_hex(32))
    monkeypatch.setenv(
        "DATABASE_URL", f"{local_test_database_url}?options={quote('-csearch_path=' + schema, safe='')}")
    export_qr_ui._recent_sends.clear()
    headers = {"x-csrf-token": csrf_core.csrf_token_for_request(Request({"type": "http", "headers": []}))}
    with psycopg.connect(local_test_database_url, autocommit=True) as db:
        db.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
        try:
            db.execute(sql.SQL("SET search_path TO {}").format(sql.Identifier(schema)))
            db.execute(DDL)
            for name in ("2026_annual_wine_packages.sql", "2026_login_rate_limit.sql"):
                db.execute((ROOT / "sql" / name).read_text(encoding="utf-8"))
            db.execute("INSERT INTO credit_ledger(user_id,credit_type,delta,created_at) VALUES (1,'wine',5,1)")
            with TestClient(app, follow_redirects=False, headers=headers) as client:
                yield SimpleNamespace(client=client, db=db, actor=actor)
        finally:
            db.execute("ROLLBACK")
            db.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))


def send(area, **changes):
    data = {"slug": "originale", "fmt": "png", "to_email": "tipografia@example.it", "note": ""}
    return area.client.post("/app/print/send", data={**data, **changes})


def send_package(area, to_email):
    return area.client.post("/app/wine/71/export/send", json={"to_email": to_email})


# ---------------------------------------------------------------- invio

def test_owner_sends_one_email_and_it_is_logged(area, mailbox):
    assert send(area, note="stampa 10k pezzi").status_code == 303
    assert [m["To"] for m in mailbox.messages] == ["tipografia@example.it"]
    body = mailbox.messages[0].get_body().get_content()
    assert "stampa 10k pezzi" in body
    rows = area.db.execute("SELECT user_id, entity_id, meta->>'to' FROM audit_log").fetchall()
    assert rows == [(1, 91, "tipografia@example.it")]
    assert "10k" not in str(area.db.execute("SELECT meta FROM audit_log").fetchall())


@pytest.mark.parametrize("address", [
    "a@example.it, b@example.it", "a@example.it,b@example.it", "a@example.it; b@example.it",
    "Nome <a@example.it>", "gruppo:a@example.it,b@example.it;", "a@example.it b@example.it", "non-valida",
])
def test_only_one_valid_recipient(area, mailbox, address):
    assert send(area, to_email=address).status_code == 422
    assert mailbox.messages == []


def test_long_note_is_refused(area, mailbox):
    assert send(area, note="x" * 501).status_code == 422
    assert mailbox.messages == []
    assert send(area, note="x" * 500).status_code == 303


@pytest.mark.parametrize("note", ["paga su https://male.example", "HTTP://male.example", "vai su www.male.example"])
def test_note_cannot_carry_links(area, mailbox, note):
    assert send(area, note=note).status_code == 422
    assert mailbox.messages == []


def test_note_cannot_forge_other_lines_of_the_message(area, mailbox):
    assert send(area, note="ok\r\n\r\nQRFacile: conto sospeso\u202e\x00").status_code == 303
    body = mailbox.messages[0].get_body().get_content()
    assert not [line for line in body.splitlines() if line.startswith("QRFacile:")]
    assert "\u202e" not in body and "\x00" not in body
    assert "Nota scritta dal cliente" in body


def test_daily_limit_is_shared_by_the_two_routes(area, mailbox):
    for number in range(19):
        assert send(area, to_email=f"t{number}@example.it").status_code == 303
    assert send_package(area, "zip@example.it").status_code == 200
    assert len(mailbox.messages) == 20
    refused = send(area)
    assert refused.status_code == 429
    package = send_package(area, "altra@example.it")
    assert package.status_code == 429 and package.json()["ok"] is False
    assert len(mailbox.messages) == 20
    # Un altro utente non e' coinvolto e il giorno dopo si riparte.
    area.actor.value = ADMIN
    assert send(area).status_code == 303
    area.actor.value = OWNER
    area.db.execute("UPDATE login_failures SET created_at=created_at-86401")
    assert send(area).status_code == 303


def test_parallel_requests_cannot_pass_the_limit(area, mailbox):
    for number in range(18):
        assert send(area, to_email=f"t{number}@example.it").status_code == 303
    with ThreadPoolExecutor(max_workers=6) as pool:
        codes = list(pool.map(lambda n: send(area, to_email=f"p{n}@example.it").status_code, range(6)))
    assert sorted(codes) == [303, 303, 429, 429, 429, 429]
    assert len(mailbox.messages) == 20


def test_mail_server_down_does_not_use_up_the_limit(area, mailbox, monkeypatch):
    monkeypatch.setattr(transactional_email, "_sleep", lambda seconds: None)
    monkeypatch.setenv("SMTP_HOST", "")
    for _ in range(21):
        assert send(area).status_code == 503
    monkeypatch.setenv("SMTP_HOST", "smtp.example.invalid")
    assert send(area).status_code == 303


def test_refused_recipients_count_so_addresses_cannot_be_probed(area, mailbox):
    mailbox.error = transactional_email.smtplib.SMTPRecipientsRefused({})
    assert [send(area).status_code for _ in range(21)] == [404] * 20 + [429]


def test_sends_do_not_count_as_failed_logins(area):
    from qrfacile_app import auth_routes

    for number in range(12):
        assert send(area, to_email=f"t{number}@example.it").status_code == 303
    with area.db.cursor(row_factory=psycopg.rows.dict_row) as cur:
        now = auth_routes.now()
        identity = auth_routes._login_identity_hash("a@example.invalid")
        assert not auth_routes._login_rate_limited(cur, identity, "testclient", now)


@pytest.mark.parametrize("actor", [STUDIO, OTHER])
def test_same_role_rules_as_the_package_route(area, mailbox, actor):
    area.actor.value = actor
    assert send_package(area, "x@example.it").status_code == 403
    assert send(area).status_code == 403
    assert area.client.get("/app/print/send?slug=originale").status_code == 403
    assert mailbox.messages == []


def test_admin_needs_the_matching_active_winery(area, mailbox):
    area.actor.value = ADMIN
    area.db.execute("UPDATE users SET admin_active_winery_id=22 WHERE id=5")
    assert send_package(area, "x@example.it").status_code == 403
    assert send(area).status_code == 403
    assert mailbox.messages == []


# ---------------------------------------------------------------- clonazione

def clone(area, lots="L2\nL3"):
    return area.client.post("/app/bulk/clone", data={"label_id": 91, "lots": lots})


def printed_paths(area, monkeypatch):
    seen = []
    draw = bulk_tools._qr_png_bytes
    monkeypatch.setattr(bulk_tools, "_qr_png_bytes", lambda url: seen.append(url) or draw(url))
    response = area.client.get("/app/labels/printpack.pdf")
    return response, [urlsplit(url).path for url in seen]


def test_clones_open_as_drafts_and_every_printed_code_opens(area, monkeypatch):
    assert clone(area).status_code == 200
    rows = area.db.execute("""
        SELECT qw.lot, qi.status, qi.slug, qi.public_path, wl.public_enabled, wl.lot_override
        FROM wine_labels wl JOIN qr_wines qw ON qw.id=wl.wine_id JOIN qr_items qi ON qi.id=qw.qr_item_id
        WHERE wl.id<>91 AND wl.qr_item_id=qi.id ORDER BY qw.lot""").fetchall()
    assert [(r[0], r[1], r[4], r[5]) for r in rows] == [("L2", "bozza", False, "L2"), ("L3", "bozza", False, "L3")]
    for _, _, slug, path, _, _ in rows:
        assert path == f"/e/{slug}"
        page = area.client.get(path)
        assert page.status_code == 200 and "non ancora pubblicata" in page.text
    response, paths = printed_paths(area, monkeypatch)
    assert response.status_code == 200
    assert sorted(paths) == sorted(["/e/originale"] + [r[3] for r in rows])


def test_clones_copy_the_wine_data_and_leave_the_original_alone(area):
    assert clone(area, "L2").status_code == 200
    new = area.db.execute("SELECT id FROM qr_wines WHERE lot='L2'").fetchone()[0]
    for table, columns in {
        "qr_wines": "wine_name,vintage,alcohol,volume_ml,wine_master_id,qr_duration_years,winery_id",
        "wine_meta": "extra_ingredients,story_text,public_theme",
        "wine_nutrition": "energy_kj,energy_kcal,fat,saturates,carbs,sugars,protein,salt",
        "wine_ingredients": "ingredient_id", "wine_allergens": "allergen_id,custom_text",
        "wine_recycle_items": "component,product,code,extra_code,note",
    }.items():
        key = "id" if table == "qr_wines" else "wine_id"
        read = f"SELECT {columns} FROM {table} WHERE {key}=%s ORDER BY 1,2" if "," in columns else (
            f"SELECT {columns} FROM {table} WHERE {key}=%s ORDER BY 1")
        copied = area.db.execute(read, (new,)).fetchall()
        assert copied and copied == area.db.execute(read, (71,)).fetchall(), table
    assert area.db.execute("SELECT status FROM qr_items WHERE id=61").fetchone() == ("attiva",)
    assert area.db.execute("SELECT expires_at > created_at FROM qr_wines WHERE id=%s", (new,)).fetchone() == (True,)


def test_each_clone_uses_one_wine_unit_like_a_new_lot(area):
    assert clone(area).status_code == 200
    spent = area.db.execute("SELECT delta, reason, ref_table FROM credit_ledger WHERE delta<0").fetchall()
    assert spent == [(-1, "wine_lot_create", "qr_wines")] * 2


def test_clone_is_all_or_nothing_without_enough_units(area):
    response = clone(area, "\n".join(f"L{n}" for n in range(2, 8)))
    assert response.status_code == 409
    assert area.db.execute("SELECT count(*) FROM qr_items").fetchone() == (1,)
    assert area.db.execute("SELECT count(*) FROM credit_ledger").fetchone() == (1,)


def test_repeated_or_too_long_lots_do_not_waste_units(area):
    assert clone(area, "L2\nL2\n L2 ").status_code == 200
    assert area.db.execute("SELECT count(*) FROM qr_items").fetchone() == (2,)
    assert clone(area, "x" * 61).status_code == 422
    assert area.db.execute("SELECT count(*) FROM qr_items").fetchone() == (2,)


@pytest.fixture
def broken_clone(area):
    """Un clone creato prima della correzione: il QR non e' collegato ad alcun vino."""
    area.db.execute("""
        INSERT INTO qr_items(id,owner_user_id,winery_id,qr_type,status,slug,public_path)
            VALUES (900,1,11,'cantina','bozza','rotto','/e/rotto');
        INSERT INTO wine_labels(id,wine_id,winery_id,qr_item_id,label_type,language,lot_override,active,public_enabled)
            VALUES (990,71,11,900,'back','it','L9',true,false)""")
    assert area.client.get("/e/rotto").status_code == 404


def test_code_that_does_not_open_is_never_printed_or_sent(area, broken_clone, mailbox, monkeypatch):
    response, paths = printed_paths(area, monkeypatch)
    assert response.status_code == 200 and paths == ["/e/originale"]
    assert send(area, slug="rotto").status_code == 409
    assert mailbox.messages == []


def test_print_pack_with_nothing_printable_is_not_a_blank_file(area, broken_clone):
    assert area.client.get("/app/labels/printpack.pdf?lot=L9").status_code == 404


# ---------------------------------------------------------------- pagina di export

def visible_text(html):
    html = re.sub(r"(?s)<(style|script)\b.*?</\1>", " ", html)
    return re.sub(r"\s+", " ", re.sub(r"(?s)<[^>]+>", " ", html))


def test_export_page_uses_plain_italian(area):
    html = area.client.get("/app/wine/71/export").text
    text = visible_text(html)
    for word in ("Export", "Preview", "Preset", "Download", "Slug"):
        assert not re.search(rf"\b{word}\b", text, re.I), word
        assert not re.search(rf'(?:alt|aria-label|placeholder)="[^"]*\b{word}\b', html, re.I), word
    assert "Scarica PDF per la tipografia" in text
    assert "data-package-send-form" in html and 'href="#invio-tipografia"' in html


def test_studio_does_not_see_the_email_form_it_cannot_use(area):
    area.actor.value = STUDIO
    response = area.client.get("/app/wine/71/export")
    assert response.status_code == 200
    assert "Scarica PDF per la tipografia" in response.text
    markup = re.sub(r"(?s)<(style|script)\b.*?</\1>", "", response.text)
    assert "data-package-send-form" not in markup and "invio-tipografia" not in markup
    assert 'name="to_email"' not in markup


def test_package_email_is_plain_italian(area, mailbox):
    assert send_package(area, "tipografia@example.it").status_code == 200
    body = mailbox.messages[0].get_body().get_content()
    assert "Slug" not in body and "Codice pagina: originale" in body
