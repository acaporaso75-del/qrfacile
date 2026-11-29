"""Native PostgreSQL checks, enabled only for the explicitly configured local test DB."""
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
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


def test_two_new_wines_share_last_unit_without_leaving_an_orphan(annual_database, monkeypatch):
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
               winery_id bigint,wine_name text,expires_at bigint,created_at bigint,updated_at bigint);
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
    barrier = Barrier(2)
    def slug():
        barrier.wait(timeout=10)  # Both requests have seen the last available unit.
        return uuid4().hex
    monkeypatch.setattr(premium_ui, "new_slug", slug)

    def create(lot):
        return premium_ui.new_wine_post(None, 9, 7, "", "", lot, "750", "", 10, "self", "")
    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(create, ["lot-a", "lot-b"]))
    assert [r.status_code for r in responses] == [303, 303]
    locations = [r.headers["location"] for r in responses]
    assert sum(url.startswith("/app/wine/") for url in locations) == 1
    assert sum(url.startswith("/app/billing?err=") for url in locations) == 1
    assert conn.execute("""SELECT (SELECT count(*) FROM qr_items), (SELECT count(*) FROM qr_wines),
                            (SELECT count(*) FROM credit_ledger WHERE delta < 0),
                            (SELECT balance FROM credit_balance WHERE user_id=1)""").fetchone() == (1, 1, 1, 0)
