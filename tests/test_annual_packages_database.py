"""Native PostgreSQL checks, enabled only for the explicitly configured local test DB."""
import asyncio
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
from urllib.parse import urlencode
from uuid import uuid4

import psycopg
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict
import pytest


@pytest.fixture
def annual_database():
    url = os.getenv("QRFACILE_TEST_DATABASE_URL", "").strip()
    if not url:
        pytest.skip("Native PostgreSQL test DB not configured; local PGlite check is separate")
    config = conninfo_to_dict(url)
    if config.get("host") not in ("127.0.0.1", "localhost", "::1") or not config.get("dbname", "").startswith("qrfacile_test_"):
        pytest.fail("Only an explicit local test database is allowed")
    schema = "annual_test_" + uuid4().hex
    with psycopg.connect(url, autocommit=True) as conn:
        conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
        conn.execute(sql.SQL("SET search_path TO {}").format(sql.Identifier(schema)))
        try:
            conn.execute("""
                CREATE TABLE orders(id bigserial PRIMARY KEY);
                CREATE TABLE credit_ledger(
                    id bigserial PRIMARY KEY, user_id bigint NOT NULL, credit_type text NOT NULL,
                    delta integer NOT NULL, reason text, ref_table text, ref_id bigint, created_at bigint NOT NULL
                );
                CREATE VIEW available_credit_ledger AS SELECT * FROM credit_ledger;
                CREATE VIEW credit_balance AS SELECT user_id,credit_type,COALESCE(SUM(delta),0) AS balance
                FROM available_credit_ledger GROUP BY user_id,credit_type;
            """)
            migration = (Path(__file__).resolve().parents[1]/"sql/2026_annual_wine_packages.sql").read_text()
            conn.execute(migration)
            conn.execute(migration)
            yield conn, url, schema
        finally:
            conn.execute("ROLLBACK")
            conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))


def test_annual_expiration_preserves_used_and_legacy_balances(annual_database):
    conn, _, _ = annual_database
    conn.execute("""
        INSERT INTO credit_ledger(user_id,credit_type,delta,reason,created_at) VALUES(1,'wine',3,'legacy',1);
        INSERT INTO credit_ledger(user_id,credit_type,delta,reason,ref_table,ref_id,created_at,expires_at)
        VALUES(1,'wine',15,'annual_purchase','orders',1,1,extract(epoch FROM now())::bigint+86400);
        INSERT INTO credit_ledger(user_id,credit_type,delta,created_at) VALUES(1,'wine',-2,1);
    """)
    assert conn.execute("SELECT annual_used FROM credit_ledger WHERE ref_id=1").fetchone()[0] == 2
    assert conn.execute("SELECT balance FROM credit_balance WHERE user_id=1").fetchone()[0] == 16
    conn.execute("UPDATE credit_ledger SET expires_at=2 WHERE ref_id=1")
    assert conn.execute("SELECT balance FROM credit_balance WHERE user_id=1").fetchone()[0] == 3


def test_concurrent_spend_cannot_overdraw(annual_database):
    conn, url, schema = annual_database
    conn.execute("INSERT INTO credit_ledger(user_id,credit_type,delta,created_at) VALUES(1,'wine',1,1)")
    barrier = Barrier(2)

    def spend():
        with psycopg.connect(url, autocommit=True) as worker:
            worker.execute(sql.SQL("SET search_path TO {}").format(sql.Identifier(schema)))
            barrier.wait(timeout=10)
            try:
                worker.execute("INSERT INTO credit_ledger(user_id,credit_type,delta,created_at) VALUES(1,'wine',-1,1)")
                return "ok"
            except psycopg.errors.CheckViolation:
                return "insufficient"

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: spend(), range(2)))
    assert sorted(results) == ["insufficient", "ok"]
    assert conn.execute("SELECT balance FROM credit_balance WHERE user_id=1").fetchone()[0] == 0


def test_annual_spend_uses_earliest_expiry_and_preserves_legacy_units(annual_database):
    conn, _, _ = annual_database
    conn.execute("""
        INSERT INTO credit_ledger(user_id,credit_type,delta,reason,created_at,expires_at)
        VALUES (1,'wine',2,'legacy',1,NULL),
               (1,'wine',4,'annual_purchase',1,extract(epoch FROM now())::bigint + 86400),
               (1,'wine',2,'annual_purchase',1,extract(epoch FROM now())::bigint + 3600);
        INSERT INTO credit_ledger(user_id,credit_type,delta,created_at) VALUES (1,'wine',-3,1);
    """)
    assert conn.execute("SELECT annual_used FROM credit_ledger WHERE expires_at IS NOT NULL ORDER BY expires_at").fetchall() == [(2,), (1,)]
    conn.execute("UPDATE credit_ledger SET expires_at=2 WHERE expires_at IS NOT NULL")
    assert conn.execute("SELECT balance FROM credit_balance WHERE user_id=1").fetchone() == (2,)


@pytest.fixture
def wine_creation(annual_database, monkeypatch):
    from qrfacile_app import premium_ui

    conn, url, schema = annual_database
    conn.execute("""
        CREATE TABLE wineries(id bigint PRIMARY KEY,name text,owner_user_id bigint);
        INSERT INTO wineries VALUES (9,'Cantina test',1);
        CREATE TABLE wines_master(id bigint PRIMARY KEY,name text,winery_id bigint);
        INSERT INTO wines_master VALUES (7,'Vino test',9);
        CREATE TABLE subscriptions(user_id bigint,winery_id bigint,status text,plan text,expires_at bigint);
        CREATE TABLE qr_items(id bigserial PRIMARY KEY,owner_user_id bigint,winery_id bigint,qr_type text,
               status text,slug text,title text,has_back int,public_path text,payload jsonb,created_at bigint,updated_at bigint);
        CREATE TABLE qr_wines(id bigserial PRIMARY KEY,qr_item_id bigint REFERENCES qr_items(id),
               winery_id bigint,wine_name text,expires_at bigint,created_at bigint,updated_at bigint,
               wine_master_id bigint,lot text,volume_ml int,alcohol text,qr_duration_years int);
        INSERT INTO credit_ledger(user_id,credit_type,delta,created_at,expires_at)
        VALUES (1,'wine',1,1,extract(epoch FROM now())::bigint + 3600);
    """)
    monkeypatch.setattr(premium_ui, "pg", lambda: psycopg.connect(url, options=f"-csearch_path={schema}"))
    monkeypatch.setattr(premium_ui, "require_csrf_or_same_origin", lambda request: None)
    monkeypatch.setattr(premium_ui, "require_any_role", lambda *args, **kwargs: {"id": 1, "role": "winery"})
    columns = {r[0] for r in conn.execute(
        "SELECT column_name FROM information_schema.columns WHERE table_schema=%s AND table_name='qr_wines'", (schema,)
    )}
    monkeypatch.setattr(premium_ui, "_columns", lambda cur, table: columns)
    return conn, premium_ui


def test_two_new_wines_share_last_unit_without_leaving_an_orphan(wine_creation, monkeypatch):
    conn, premium_ui = wine_creation
    barrier = Barrier(2)
    def slug():
        barrier.wait(timeout=10)  # Both requests have seen the last available unit.
        return uuid4().hex
    monkeypatch.setattr(premium_ui, "new_slug", slug)

    def create(lot):
        return premium_ui.new_wine_post(None, 9, 7, "", "", lot, "750", trade_format_id=0, alcohol="", qr_duration_years=10,
                                        studio_work_mode="self", invite_studio_email="")
    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(create, ["lot-a", "lot-b"]))
    assert [r.status_code for r in responses] == [303, 303]
    locations = [r.headers["location"] for r in responses]
    assert sum(url.startswith("/app/wine/") for url in locations) == 1
    assert sum(url.startswith("/app/billing?err=") for url in locations) == 1
    assert conn.execute("""SELECT (SELECT count(*) FROM qr_items), (SELECT count(*) FROM qr_wines),
                            (SELECT count(*) FROM credit_ledger WHERE delta < 0),
                            (SELECT balance FROM credit_balance WHERE user_id=1)""").fetchone() == (1, 1, 1, 0)


@pytest.fixture
def gs1_creation(wine_creation):
    from fastapi import FastAPI

    conn, premium_ui = wine_creation
    migration = Path(__file__).resolve().parents[1] / "sql/2026_gs1_print.sql"
    conn.execute(migration.read_text(encoding="utf-8"))
    conn.execute("""
        INSERT INTO wines_master VALUES (8,'Altro vino',9);
        INSERT INTO wine_trade_formats VALUES (11,7,1500,'04006381333931'), (12,8,500,NULL);
    """)
    app = FastAPI()
    app.include_router(premium_ui.router)
    app.state.gs1_print = True

    async def submit(format_id, lot="NEW", years=10):
        body = urlencode(dict(winery_id=9, wine_master_id=7, trade_format_id=format_id,
                              lot=lot, volume_ml=750, alcohol="13", qr_duration_years=years)).encode()
        messages = []

        async def receive():
            return {"type": "http.request", "body": body, "more_body": False}

        async def send(message):
            messages.append(message)

        await app({"type": "http", "method": "POST", "path": "/app/new-wine",
                   "query_string": b"", "headers": [(b"content-type", b"application/x-www-form-urlencoded")]},
                  receive, send)
        response = messages[0]
        location = dict(response["headers"]).get(b"location", b"").decode()
        return response["status"], location.split("?")[0]

    return conn, premium_ui, submit


def test_legacy_lot_arguments_and_saved_format_form_share_credits(gs1_creation):
    conn, premium_ui, submit = gs1_creation
    conn.execute("""
        INSERT INTO credit_ledger(user_id,credit_type,delta,created_at,expires_at)
        VALUES (1,'wine',4,1,extract(epoch FROM now())::bigint + 3600);
    """)
    legacy = premium_ui.new_wine_post(None, 9, 7, "", "", "OLD", "375", "12.5", 25, "self", "")
    assert legacy.status_code == 303 and legacy.headers["location"].startswith("/app/wine/")

    assert asyncio.run(submit(12))[0] == 422  # Format belongs to another wine.
    assert asyncio.run(submit(11))[0] == 303
    assert asyncio.run(submit(11))[0] == 409  # Same GTIN and lot, no second debit.
    assert conn.execute("""
        SELECT w.lot,w.volume_ml,w.alcohol,w.qr_duration_years,g.gtin
        FROM qr_wines w LEFT JOIN wine_gs1_lots g ON g.wine_id=w.id ORDER BY w.id
    """).fetchall() == [("OLD", 375, "12.5", 25, None), ("NEW", 1500, "13", 10, "04006381333931")]
    assert conn.execute("SELECT count(*) FROM qr_items").fetchone() == (2,)
    assert conn.execute("SELECT balance FROM credit_balance WHERE user_id=1").fetchone() == (2,)


@pytest.mark.parametrize("second_lot,loser", [("A", (409, "")), ("B", (303, "/app/billing"))])
def test_parallel_gs1_lots_leave_only_the_paid_wine(gs1_creation, monkeypatch, second_lot, loser):
    conn, premium_ui, submit = gs1_creation
    # One annual credit from the fixture, plus one more. A 25-year QR consumes both.
    conn.execute("""
        INSERT INTO credit_ledger(user_id,credit_type,delta,created_at,expires_at)
        VALUES (1,'wine',1,1,extract(epoch FROM now())::bigint + 3600)
    """)
    barrier = Barrier(2)

    def slug():
        barrier.wait(timeout=10)  # Both requests passed the preliminary balance check.
        return uuid4().hex

    monkeypatch.setattr(premium_ui, "new_slug", slug)

    async def race():
        return await asyncio.gather(submit(11, "A", 25), submit(11, second_lot, 25))

    responses = asyncio.run(race())
    assert loser in responses
    (winning_lot, location), = [
        (lot, path) for lot, (status, path) in zip(("A", second_lot), responses)
        if status == 303 and path.startswith("/app/wine/")
    ]
    assert conn.execute("""
        SELECT (SELECT count(*) FROM qr_items), (SELECT count(*) FROM qr_wines),
               (SELECT count(*) FROM wine_gs1_lots), (SELECT count(*) FROM credit_ledger WHERE delta<0),
               (SELECT balance FROM credit_balance WHERE user_id=1)
    """).fetchone() == (1, 1, 1, 1, 0)
    (wine_id, *details), = conn.execute("""
        SELECT w.id, g.lot, w.lot, w.volume_ml, w.qr_duration_years, c.delta
        FROM qr_wines w JOIN wine_gs1_lots g ON g.wine_id=w.id
        JOIN credit_ledger c ON c.ref_table='qr_wines' AND c.ref_id=w.id
        JOIN qr_items i ON i.id=w.qr_item_id
        WHERE g.gtin='04006381333931'
    """).fetchall()
    assert location == f"/app/wine/{wine_id}/compliance#ingredienti"
    assert details == [winning_lot, winning_lot, 1500, 25, -2]
