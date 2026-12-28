"""Nuovo lotto: un invio ripetuto non crea due lotti e non consuma due QR (PostgreSQL)."""
import re
import time
from concurrent.futures import ThreadPoolExecutor
from html import unescape
from threading import Barrier
from uuid import uuid4

import psycopg
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from psycopg import sql
from psycopg.rows import dict_row

from qrfacile_app import auth_core, premium_ui

WINERY = {"id": 1, "role": "winery", "email": "cantina@example.invalid"}
STUDIO = {"id": 3, "role": "studio", "email": "studio@example.invalid"}
DDL = """
CREATE TABLE users(id bigint PRIMARY KEY,email text,role text);
INSERT INTO users VALUES (1,'cantina@example.invalid','winery'),(2,'altra@example.invalid','winery'),
                         (3,'studio@example.invalid','studio');
CREATE TABLE studios(user_id bigint,company_name text);
CREATE TABLE wineries(id bigint PRIMARY KEY,name text,owner_user_id bigint);
INSERT INTO wineries VALUES (9,'Cantina test',1),(10,'Altra cantina',2);
CREATE TABLE studio_clients(studio_user_id bigint,winery_id bigint,can_view bool,can_edit bool,can_create bool,
                            created_at timestamptz DEFAULT now());
INSERT INTO studio_clients VALUES (3,9,true,true,true),(3,10,true,true,false);
CREATE TABLE wines_master(id bigint PRIMARY KEY,name text,winery_id bigint);
INSERT INTO wines_master VALUES (7,'Vino test',9),(8,'Secondo vino',9);
CREATE TABLE subscriptions(user_id bigint,winery_id bigint,status text,plan text,expires_at bigint);
CREATE TABLE orders(id bigserial PRIMARY KEY);
CREATE TABLE credit_ledger(id bigserial PRIMARY KEY,user_id bigint NOT NULL,credit_type text NOT NULL,
       delta integer NOT NULL,reason text,ref_table text,ref_id bigint,created_at bigint NOT NULL);
CREATE VIEW available_credit_ledger AS SELECT * FROM credit_ledger;
CREATE VIEW credit_balance AS SELECT user_id,credit_type,COALESCE(SUM(delta),0) AS balance
       FROM available_credit_ledger GROUP BY user_id,credit_type;
CREATE TABLE qr_items(id bigserial PRIMARY KEY,owner_user_id bigint,winery_id bigint,qr_type text,
       status text,slug text UNIQUE,title text,has_back int,public_path text,payload jsonb,
       created_at bigint,updated_at bigint);
CREATE TABLE qr_wines(id bigserial PRIMARY KEY,qr_item_id bigint REFERENCES qr_items(id),winery_id bigint,
       wine_name text,vintage text,expires_at bigint,created_at bigint,updated_at bigint,
       wine_master_id bigint,lot text,volume_ml int,alcohol text,qr_duration_years int);
"""


class Shop:
    def __init__(self, conn, app):
        self.conn, self.app, self.user = conn, app, dict(WINERY)

    def client(self):
        return TestClient(self.app, follow_redirects=False, raise_server_exceptions=False)

    def page(self, winery_id=9):
        with self.client() as http:
            response = http.get("/app/new-wine", params={"winery_id": winery_id, "wine_master_id": 7})
        assert response.status_code == 200
        return response.text

    def form(self, **changes):
        """The fields a browser would send from a freshly opened page."""
        fields = {"winery_id": "9", "wine_master_id": "7", "vintage": "2023", "lot": "L1", "volume_ml": "750",
                  "alcohol": "13", "qr_duration_years": "10"}
        for tag in re.findall(r"<input\b[^>]*type=\"hidden\"[^>]*>", self.page()):
            name = re.search(r'name="([^"]+)"', tag)
            value = re.search(r'value="([^"]*)"', tag)
            if name:
                fields[name[1]] = unescape(value[1]) if value else ""
        return {**fields, **changes}

    def send(self, fields):
        with self.client() as http:
            return http.post("/app/new-wine", data=fields)

    def credits(self, amount, user_id=1):
        self.conn.execute(
            "INSERT INTO credit_ledger(user_id,credit_type,delta,created_at) VALUES (%s,'wine',%s,1)",
            (user_id, amount),
        )

    def totals(self):
        """QR, lots, debits, balance."""
        return self.conn.execute("""
            SELECT (SELECT count(*) FROM qr_items),(SELECT count(*) FROM qr_wines),
                   (SELECT count(*) FROM credit_ledger WHERE delta<0),
                   (SELECT COALESCE(sum(delta),0) FROM credit_ledger WHERE user_id=1)
        """).fetchone()


@pytest.fixture
def shop(local_test_database_url, monkeypatch):
    from pathlib import Path

    url = local_test_database_url
    schema = "nuovo_lotto_" + uuid4().hex
    with psycopg.connect(url, autocommit=True) as conn:
        conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
        conn.execute(sql.SQL("SET search_path TO {}").format(sql.Identifier(schema)))
        try:
            conn.execute(DDL)
            migration = Path(__file__).resolve().parents[1] / "sql/2026_annual_wine_packages.sql"
            conn.execute(migration.read_text(encoding="utf-8"))
            columns = {r[0] for r in conn.execute(
                "SELECT column_name FROM information_schema.columns WHERE table_schema=%s AND table_name='qr_wines'",
                (schema,),
            )}

            def connect():
                return psycopg.connect(url, row_factory=dict_row, options=f"-csearch_path={schema}")

            app = FastAPI()
            app.include_router(premium_ui.router)
            state = Shop(conn, app)
            for module in (auth_core, premium_ui):
                monkeypatch.setattr(module, "pg", connect)
            monkeypatch.setattr(auth_core, "get_current_user", lambda request: dict(state.user))
            monkeypatch.setattr(premium_ui, "require_csrf_or_same_origin", lambda request: None)
            monkeypatch.setattr(premium_ui, "_columns", lambda cur, table: columns)
            yield state
        finally:
            conn.execute("ROLLBACK")
            conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))


def path(response):
    return response.headers["location"].split("?")[0].split("#")[0]


# ---------------------------------------------------------------- voce 10


@pytest.mark.parametrize("credits,left", [(1, 0), (5, 4)])
def test_two_simultaneous_clicks_create_and_charge_one_lot(shop, monkeypatch, credits, left):
    shop.credits(credits)
    fields = shop.form()
    start, waited = Barrier(2), []

    def slug():
        # The first request stays inside its transaction until the second one is
        # really waiting on another connection (or 3 seconds, without protection).
        deadline = time.monotonic() + 3
        with psycopg.connect(shop.conn.info.dsn, password=shop.conn.info.password, autocommit=True) as watcher:
            while time.monotonic() < deadline:
                if watcher.execute(
                    "SELECT 1 FROM pg_locks WHERE locktype='advisory' AND NOT granted"
                ).fetchone():
                    waited.append(True)
                    break
                time.sleep(0.02)
        return uuid4().hex

    monkeypatch.setattr(premium_ui, "new_slug", slug)

    def click(_):
        start.wait(timeout=10)
        return shop.send(fields)

    with ThreadPoolExecutor(max_workers=2) as pool:
        answers = list(pool.map(click, range(2)))
    assert shop.totals() == (1, 1, 1, left)
    assert waited == [True]
    assert [a.status_code for a in answers] == [303, 303]
    (wine_id,), = shop.conn.execute("SELECT id FROM qr_wines").fetchall()
    assert {path(a) for a in answers} == {f"/app/wine/{wine_id}/compliance"}
    assert sum("msg=" in a.headers["location"] for a in answers) == 1  # only the repeated one explains


def test_repeated_submission_of_a_25_year_lot_is_charged_once(shop):
    shop.credits(4)
    fields = shop.form(qr_duration_years="25")
    first, second = shop.send(fields), shop.send(fields)
    assert shop.totals() == (1, 1, 1, 2)
    assert path(first) == path(second)


def test_two_identical_lots_made_on_purpose_stay_possible(shop):
    shop.credits(5)
    first, second = shop.send(shop.form()), shop.send(shop.form())
    assert shop.totals() == (2, 2, 2, 3)
    assert path(first) != path(second)


def test_going_back_and_changing_the_lot_creates_another_lot(shop):
    shop.credits(5)
    fields = shop.form()
    shop.send(fields)
    shop.send({**fields, "lot": "L2"})
    shop.send({**fields, "lot": "L2"})
    assert shop.totals() == (2, 2, 2, 3)
    assert shop.conn.execute("SELECT lot FROM qr_wines ORDER BY id").fetchall() == [("L1",), ("L2",)]


def test_failed_creation_can_be_retried_from_the_same_page(shop, monkeypatch):
    shop.credits(5)
    fields = shop.form()

    def broken():
        raise RuntimeError("synthetic")

    with monkeypatch.context() as patch:
        patch.setattr(premium_ui, "new_slug", broken)
        assert shop.send(fields).status_code == 500
    assert shop.totals() == (0, 0, 0, 5)
    assert shop.send(fields).status_code == 303
    assert shop.totals() == (1, 1, 1, 4)


def test_invalid_form_key_never_creates_a_lot(shop):
    shop.credits(5)
    answer = shop.send(shop.form(creation_key="x"))
    assert answer.status_code == 422 and "Controlla i dati e riprova" in answer.text
    assert shop.totals() == (0, 0, 0, 5)
    assert 'name="creation_key" value="x"' not in answer.text


def test_button_says_the_cost_and_is_locked_while_sending(shop):
    shop.credits(5)
    html = shop.page()
    assert "Crea il lotto (usa 1 QR)" in html
    assert "Creazione in corso…" in html
    assert '<option value="10" data-cost="1" selected>' in html
    assert '<option value="25" data-cost="2">' in html
    assert "spesso dopo la lettera L" in html


@pytest.mark.parametrize("volume", ["", "abc", "0", "-5", "5001", "0,75"])
def test_wrong_volume_is_explained_and_keeps_what_was_written(shop, volume):
    shop.credits(5)
    answer = shop.send(shop.form(
        volume_ml=volume, wine_master_id="8", vintage='20"><b>', lot="L77", alcohol="12,5", qr_duration_years="25"))
    assert answer.status_code == 422
    html = answer.text
    assert shop.totals() == (0, 0, 0, 5)
    assert "Scrivi il volume in ml, da 1 a 5000." in html and 'role="alert"' in html.replace("'", '"')
    assert "<option value='8' selected>" in html
    assert 'value="20&quot;&gt;&lt;b&gt;"' in html and 'value="L77"' in html and 'value="12,5"' in html
    assert '<option value="25" data-cost="2" selected>' in html
    assert "Crea il lotto (usa 2 QR)" in html
    assert re.search(r'id="wine-volume-ml"[^>]*aria-invalid="true"', html)


# ---------------------------------------------------------------- voci 11, 14, 16, 19, 23


def test_new_lot_page_does_not_offer_a_studio_choice_without_effect(shop):
    html = shop.page()
    assert "studio_work_mode" not in html and "assigned_studio_user_id" not in html
    assert "invite_studio_email" not in html
    assert "Lavori con uno studio grafico?" in html and 'href="/app/winery/settings"' in html


def test_after_creation_the_next_step_opens(shop):
    shop.credits(1)
    location = shop.send(shop.form()).headers["location"]
    (wine_id,), = shop.conn.execute("SELECT id FROM qr_wines").fetchall()
    assert location == f"/app/wine/{wine_id}/compliance#ingredienti"


def test_studio_sees_the_qr_balance_of_the_winery_that_pays(shop):
    shop.credits(4)
    shop.credits(37, user_id=3)
    shop.user = dict(STUDIO)
    html = shop.page()
    assert '<div class="newWineCreditValue">4</div>' in html
    assert "QR vino della cantina" in html
    # Without permission to create, the balance of the winery is not shown.
    html = shop.page(winery_id=10)
    assert "newWineCreditValue\">" not in html


@pytest.mark.parametrize("balance,years,text", [
    (0, "10", "La cantina non ha QR vino disponibili: chiedile di acquistarne."),
    (1, "25", "La cantina non ha abbastanza QR vino: chiedile di acquistarne."),
])
def test_studio_without_winery_qr_is_told_to_ask_the_winery(shop, balance, years, text):
    if balance:
        shop.credits(balance)
    shop.credits(37, user_id=3)
    shop.user = dict(STUDIO)
    answer = shop.send(shop.form(qr_duration_years=years, lot="L55"))
    assert answer.status_code == 409
    assert text in answer.text and 'value="L55"' in answer.text
    assert "/app/billing?err" not in answer.text
    assert shop.totals() == (0, 0, 0, balance)


def test_winery_without_qr_still_goes_to_its_purchases(shop):
    answer = shop.send(shop.form())
    assert answer.status_code == 303 and path(answer) == "/app/billing"
    assert "wine" not in answer.headers["location"]


def test_plain_words_and_accessible_headings(shop):
    shop.user = dict(STUDIO)
    lot_page = shop.page()
    with shop.client() as http:
        lot_msg = http.get("/app/new-wine", params={"winery_id": 9, "msg": "Fatto"}).text
        label_page = http.get("/app/new-label", params={"msg": "Fatto"}).text
    for html in (lot_page, label_page):
        assert "permesso di creare" in html and "<b>create</b>" not in html
        assert len(re.findall(r"<h1\b", html)) == 1
    assert "Governance" not in label_page and "Chi pubblica" in label_page
    for html in (lot_msg, label_page):
        assert re.search(r'class="note note-ok"[^>]*role="status"', html)
