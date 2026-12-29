"""Invio alla tipografia, file di stampa e pagina di export su PostgreSQL vero.

L'SMTP e' sempre finto: nessun test di questo file puo' spedire un'email.
"""
from __future__ import annotations

import html
import io
import re
import secrets
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import quote, urlsplit
from uuid import uuid4

import idna
import psycopg
import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from psycopg import sql

from qrfacile_app import auth_core, auth_routes, bulk_tools, csrf_core, export_qr_ui, labels_search, public, send_print
from qrfacile_app.export_qr_ui import plain_text_line
from qrfacile_app.services import transactional_email

ROOT = Path(__file__).resolve().parents[1]
OWNER, OTHER, STUDIO, ADMIN = (1, "winery"), (2, "winery"), (3, "studio"), (5, "admin")

DDL = """
CREATE TABLE users(id bigint PRIMARY KEY, email text, role text, admin_active_winery_id bigint,
    pass_hash text, email_verified int, email_verification_required int);
INSERT INTO users(id,email,role,admin_active_winery_id) VALUES (1,'a@example.invalid','winery',NULL),(2,'b@example.invalid','winery',NULL),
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
    for module in (send_print, bulk_tools, export_qr_ui, labels_search, public, auth_routes):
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
    rows = area.db.execute("SELECT user_id, entity_id, meta->>'to', ip, user_agent FROM audit_log").fetchall()
    assert rows == [(1, 91, "tipografia@example.it", None, None)]
    assert "10k" not in str(area.db.execute("SELECT meta FROM audit_log").fetchall())


@pytest.mark.parametrize("address", [
    "a@example.it, b@example.it", "a@example.it,b@example.it", "a@example.it; b@example.it",
    "Nome <a@example.it>", "gruppo:a@example.it,b@example.it;", "a@example.it b@example.it", "non-valida",
    "a\x00@example.it", "a\x7f@example.it", "a\u200b@example.it", "a@exam\u200bple.it", "a@example.it\u200b", "\x00a@example.it",
    "\u00e0@example.it", "a@example..it", ".a@example.it", "a@-example.it", "a@example", "a@example.1", "a@exa_mple.it",
])
def test_only_one_valid_recipient(area, mailbox, address):
    assert send(area, to_email=address).status_code == 422
    assert mailbox.messages == []


def test_long_note_is_refused(area, mailbox):
    assert send(area, note="x" * 501).status_code == 422
    assert mailbox.messages == []
    assert send(area, note="x" * 500).status_code == 303


@pytest.mark.parametrize("typed, sent", [
    ("Stampa@Example.IT ", "stampa@example.it"),
    ("info@tipografia-citt\u00e0.it", "info@" + idna.encode("tipografia-citt\u00e0.it").decode()),
])
def test_recipient_domain_is_always_ascii(area, mailbox, typed, sent):
    assert send(area, to_email=typed).status_code == 303
    assert send_package(area, typed).status_code == 200
    assert [m["To"] for m in mailbox.messages] == [sent] * 2


def test_package_route_uses_the_same_recipient_rules(area, mailbox):
    for address in ("a@example.it,b@example.it", "a\x00@example.it", "a@exam\u200bple.it"):
        assert send_package(area, address).status_code == 422
    assert mailbox.messages == []


# Forme che i programmi di posta trasformano da soli in link.
CLICKABLE = re.compile(r"[a-z][a-z0-9+-]*:\S|[\w-][.\u2024\u3002\uff0e\uff61][^\W\d]", re.I)


@pytest.mark.parametrize("text", [
    "vedi https://example.org/a", "HTTP://example.org", "www.example.org", "bit.ly/x", "example.org/paga",
    "ftp://example.org", "mailto:a@example.org", "a@example.org", "example\u3002org", "bit.\u200bly/x",
    "https:\u200b//example.org",
])
def test_customer_text_is_never_clickable(area, mailbox, text):
    area.db.execute("UPDATE wineries SET name=%s WHERE id=11", (text,))
    area.db.execute("UPDATE wine_labels SET lot_override=%s WHERE id=91", (text,))
    area.db.execute("UPDATE qr_wines SET wine_name=%s, lot=%s WHERE id=71", (text, text))
    assert send(area, note=text).status_code == 303
    assert send_package(area, "tipografia@example.it").status_code == 200
    for message in mailbox.messages:
        assert not CLICKABLE.search(message.get_body().get_content())
    assert not CLICKABLE.search(mailbox.messages[1]["Subject"])


@pytest.mark.parametrize("note", [
    "10/12 mm", "0,75 l", "0.75 l", "stampa 10k pezzi, back IT lotto L24-001", "consegna ore 10:30, carta 90 g/m\u00b2",
    "Va bene. Grazie!", "lotto L.24 (retro)",
])
def test_ordinary_notes_are_unchanged(area, mailbox, note):
    assert send(area, note=note).status_code == 303
    body = mailbox.messages[0].get_body().get_content()
    assert f"--- Nota scritta dal cliente, non da QRFacile ---\n> {note}\n--- Fine" in body


def test_note_is_a_single_line_of_text(area, mailbox):
    assert send(area, note="ok\r\n\r\n--- Fine\u202e\x00").status_code == 303
    body = mailbox.messages[0].get_body().get_content()
    assert "\n> ok --- Fine\n--- Fine della nota del cliente ---" in body
    assert send(area).status_code == 303
    assert "Nota" not in mailbox.messages[1].get_body().get_content()


def test_login_page_cannot_change_the_send_counter(area, mailbox):
    def failed_login(email):
        response = area.client.post("/login", data={"email": email, "password": uuid4().hex})
        assert response.status_code == 200 and "Email o password sbagliate" in response.text

    assert send(area).status_code == 303
    key = area.db.execute("SELECT trim(identity_hash) FROM login_failures").fetchone()[0]
    assert not re.fullmatch(r"[0-9a-f]{64}", key)
    for _ in range(10):
        failed_login("print-email:1")
        failed_login(key)
    # Il vero /login ha registrato i tentativi, ma con un'altra chiave.
    assert area.db.execute("SELECT count(*) > 1 FROM login_failures").fetchone() == (True,)
    assert area.db.execute("SELECT count(*) FROM login_failures WHERE identity_hash=%s", (key,)).fetchone() == (1,)
    for number in range(19):
        assert send(area, to_email=f"t{number}@example.it").status_code == 303
    assert send(area).status_code == 429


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


def test_limit_holds_with_parallel_requests(area, mailbox):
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


def test_refused_recipient_counts_as_a_send(area, mailbox):
    mailbox.error = transactional_email.smtplib.SMTPRecipientsRefused({})
    assert [send(area).status_code for _ in range(21)] == [404] * 20 + [429]


def test_sends_do_not_count_as_failed_logins(area):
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


# ---------------------------------------------------------------- file di stampa

def printed_paths(area, monkeypatch):
    seen = []
    draw = bulk_tools._qr_png_bytes
    monkeypatch.setattr(bulk_tools, "_qr_png_bytes", lambda url: seen.append(url) or draw(url))
    response = area.client.get("/app/labels/printpack.pdf?avviso_letto=1")
    return response, [urlsplit(url).path for url in seen]


@pytest.fixture
def unlinked_label(area):
    """Etichetta il cui QR non e' collegato ad alcun vino."""
    area.db.execute("""
        INSERT INTO qr_items(id,owner_user_id,winery_id,qr_type,status,slug,public_path)
            VALUES (900,1,11,'cantina','bozza','rotto','/e/rotto');
        INSERT INTO wine_labels(id,wine_id,winery_id,qr_item_id,label_type,language,lot_override,active,public_enabled)
            VALUES (990,71,11,900,'back','it','L9',true,false)""")
    assert area.client.get("/e/rotto").status_code == 404


def test_code_that_does_not_open_is_never_printed_or_sent(area, unlinked_label, mailbox, monkeypatch):
    response, paths = printed_paths(area, monkeypatch)
    assert response.status_code == 200 and paths == ["/e/originale"]
    assert send(area, slug="rotto").status_code == 409
    assert mailbox.messages == []


def test_print_pack_with_nothing_printable_is_not_a_blank_file(area, unlinked_label):
    response = area.client.get("/app/labels/printpack.pdf?lot=L9")
    assert response.status_code == 404 and "non apre nessuna pagina: 1" in response.json()["detail"]


@pytest.fixture
def label_without_qr(area):
    area.db.execute("""INSERT INTO wine_labels(id,wine_id,winery_id,qr_item_id,label_type,language,active,public_enabled)
                       VALUES (991,71,11,NULL,'back','it',true,false)""")


def test_print_pack_warns_on_screen_and_never_inside_the_pdf(area, unlinked_label, label_without_qr):
    warning = area.client.get("/app/labels/printpack.pdf?q=ros&label_type=back")
    assert warning.status_code == 200 and warning.headers["content-type"].startswith("text/html")
    assert "Etichette senza QR: 1" in warning.text
    assert "Etichette con un QR che non apre nessuna pagina: 1" in warning.text
    assert "QR nel PDF: 1" in warning.text
    link = html.unescape(re.search(r'href="(/app/labels/printpack\.pdf[^"]*)"', warning.text).group(1))
    assert "q=ros" in link and "label_type=back" in link
    pdf = area.client.get(link)
    assert pdf.headers["content-type"] == "application/pdf"
    assert len(re.findall(rb"/Type /Page\b", pdf.content)) == 1


def test_print_pack_without_skipped_labels_opens_directly(area):
    assert area.client.get("/app/labels/printpack.pdf").headers["content-type"] == "application/pdf"


@pytest.mark.parametrize("actor", [OWNER, STUDIO])
def test_zip_leaves_out_the_same_codes_and_lists_them(area, unlinked_label, label_without_qr, monkeypatch, actor):
    area.db.execute("INSERT INTO label_collaborators VALUES (990,3,true,true,true,true,true),(991,3,true,true,true,true,true)")
    area.actor.value = actor
    seen = []
    draw = labels_search._qr_png
    monkeypatch.setattr(labels_search, "_qr_png", lambda url: seen.append(url) or draw(url))
    response = area.client.get("/app/labels/export-zip?ids=91,990,991")
    assert response.status_code == 200 and response.headers["x-qr-saltati"] == "2"
    assert [urlsplit(url).path for url in seen] == ["/e/originale"]
    with zipfile.ZipFile(io.BytesIO(response.content)) as files:
        assert len(files.namelist()) == 2
        note = files.read("LEGGIMI-QR-saltati.txt").decode("utf-8")
    assert "etichetta 990, Rosso: il QR non apre nessuna pagina" in note
    assert "etichetta 991, Rosso: senza QR" in note
    only_valid = area.client.get("/app/labels/export-zip?ids=91")
    with zipfile.ZipFile(io.BytesIO(only_valid.content)) as files:
        assert files.namelist() == ["Rosso_91.png"]
    assert area.client.get("/app/labels/export-zip?ids=990").status_code == 404


PRINT_FILES = ["/app/labels/printpack.pdf?avviso_letto=1", "/app/labels/export-zip?ids=91,992"]


@pytest.fixture
def two_wines(area):
    """Due vini della stessa cantina, entrambi affidati allo studio."""
    area.db.execute("""
        INSERT INTO qr_items(id,owner_user_id,winery_id,qr_type,status,slug,public_path)
            VALUES (902,1,11,'cantina','attiva','secondo','/e/secondo');
        INSERT INTO qr_wines(id,qr_item_id,winery_id,wine_name,lot) VALUES (72,902,11,'Bianco','L2');
        INSERT INTO wine_labels(id,wine_id,winery_id,qr_item_id,label_type,language,active,public_enabled)
            VALUES (992,72,11,902,'back','it',true,true);
        INSERT INTO label_collaborators VALUES (992,3,true,true,true,true,true)""")


@pytest.mark.parametrize("path", PRINT_FILES)
@pytest.mark.parametrize("actor,can_view,can_export,expected", [
    (STUDIO, True, True, {"/e/originale", "/e/secondo"}),
    (STUDIO, True, False, {"/e/originale"}),
    (STUDIO, False, True, {"/e/originale"}),
    (OWNER, True, False, {"/e/originale", "/e/secondo"}),
    (ADMIN, True, False, {"/e/originale", "/e/secondo"}),
])
def test_print_files_follow_the_download_permission(area, two_wines, monkeypatch, path, actor, can_view, can_export, expected):
    area.db.execute("UPDATE label_collaborators SET can_view=%s, can_export=%s WHERE wine_label_id=992", (can_view, can_export))
    area.actor.value = actor
    seen = []
    for module, name in ((bulk_tools, "_qr_png_bytes"), (labels_search, "_qr_png")):
        draw = getattr(module, name)
        monkeypatch.setattr(module, name, lambda url, draw=draw: seen.append(urlsplit(url).path) or draw(url))
    assert area.client.get(path).status_code == 200
    assert len(seen) == len(expected) and set(seen) == expected


@pytest.mark.parametrize("path", PRINT_FILES)
def test_no_print_file_without_any_download_permission(area, path):
    area.db.execute("UPDATE label_collaborators SET can_export=false")
    area.actor.value = STUDIO
    assert area.client.get(path).status_code == 404


# ---------------------------------------------------------------- pagina di export

def visible_text(html):
    html = re.sub(r"(?s)<(style|script)\b.*?</\1>", " ", html)
    return re.sub(r"\s+", " ", re.sub(r"(?s)<[^>]+>", " ", html))


def test_export_page_uses_plain_italian(area):
    page = area.client.get("/app/wine/71/export").text
    text = visible_text(page)
    for word in ("Export", "Preview", "Preset", "Download", "Slug"):
        assert not re.search(rf"\b{word}\b", text, re.I), word
        assert not re.search(rf'(?:alt|aria-label|placeholder)="[^"]*\b{word}\b', page, re.I), word
    assert "Scarica PDF per la tipografia" in text
    assert "data-package-send-form" in page and 'href="#invio-tipografia"' in page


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


@pytest.mark.parametrize("text", [
    "S.r.l.", "S.p.A.", "Cantina Rossi S.r.l.", "F.lli Bianchi", "L24.A1", "L24.AB", "lotto 24.10.A", "0.75 l",
])
def test_company_names_and_lots_reach_the_printer_unchanged(text):
    assert plain_text_line(text) == text


@pytest.mark.parametrize("text", ["bit.ly/x", "t.co/x", "https://example.org", "www.example.org", "paga su example.org"])
def test_web_addresses_are_not_clickable(text):
    assert not re.search(r"[^\W\d_]\.[^\W\d_]{2}|://", plain_text_line(text))
