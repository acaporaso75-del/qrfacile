"""Base schema for vertical modules (QRFacile Link and following)."""
from __future__ import annotations

import os
from pathlib import Path
from urllib.parse import urlsplit

import psycopg
import pytest
from psycopg.rows import dict_row
from starlette.requests import Request

ROOT = Path(__file__).resolve().parents[1]
MIGRATION = ROOT / "sql" / "2026_vertical_modules_base.sql"


def _database_url() -> str:
    url = os.getenv("QRFACILE_TEST_DATABASE_URL", "").strip()
    if not url:
        pytest.skip("QRFACILE_TEST_DATABASE_URL non configurata")
    parsed = urlsplit(url)
    if parsed.hostname not in {"localhost", "127.0.0.1", "::1"} or not parsed.path.lstrip("/").startswith("qrfacile_test_"):
        pytest.fail("Solo database di test locali")
    return url


@pytest.mark.integration
def test_vertical_modules_migration_is_idempotent_and_keeps_beta_codes(monkeypatch):
    from qrfacile_app import public as labels
    from qrfacile_app.modules import public as links

    url = _database_url()

    def read_only_db():
        conn = psycopg.connect(url, row_factory=dict_row)
        conn.read_only = True
        return conn

    monkeypatch.setattr(labels, "pg", read_only_db)
    monkeypatch.setattr(links, "pg", read_only_db)

    def check_printed_chain():
        def request(path):
            return Request({"type": "http", "method": "GET", "path": path, "query_string": b"",
                            "headers": [(b"user-agent", b"qrfacile-historic-qr-check")]})

        # The old sticker starts at /e/. Exercise both handlers against the
        # real fixture schema, but never visit the external destination.
        first = labels.public_label(request("/e/AAA"), "AAA")
        assert (first.status_code, first.headers["location"]) == (301, "/d/AAA")
        alias = first.headers["location"]
        second = links.link_public(request(alias), alias.removeprefix("/d/"))
        assert (second.status_code, second.headers["location"]) == (302, "https://example.test/listino")
        assert second.headers["Cache-Control"] == "no-store"

    with psycopg.connect(url, autocommit=True) as conn:
        conn.execute("DROP SCHEMA public CASCADE")
        conn.execute("CREATE SCHEMA public")
        conn.execute(
            """
            CREATE TABLE users (id bigserial PRIMARY KEY, email text, role text NOT NULL);
            ALTER TABLE users ADD CONSTRAINT users_role_check
              CHECK (role IN ('admin','winery','studio','collaborator'));
            CREATE TABLE qr_items (
              id bigserial PRIMARY KEY, owner_user_id bigint, qr_type text, status text,
              slug text UNIQUE, payload jsonb
            );
            CREATE TABLE wineries (id bigint PRIMARY KEY, owner_user_id bigint, name text, logo_path text);
            CREATE TABLE qr_wines (
              id bigint PRIMARY KEY, qr_item_id bigint, winery_id bigint, wine_name text,
              vintage text, lot text, alcohol numeric, volume_ml int
            );
            CREATE TABLE wine_meta (wine_id bigint PRIMARY KEY, public_theme text, extra_ingredients text);
            INSERT INTO users (email, role) VALUES ('a@example.test', 'winery');
            INSERT INTO qr_items (owner_user_id, qr_type, status, slug, payload)
            VALUES (1, 'external', 'attiva', 'AAA', '{"url": "https://example.test/listino"}');
            """
        )
        check_printed_chain()
        sql = MIGRATION.read_text(encoding="utf-8")
        conn.execute(sql)
        conn.execute(sql)
        check_printed_chain()

        switches = dict(conn.execute("SELECT key, enabled FROM module_switches").fetchall())
        assert switches == {
            "link": False,
            "link_sales_it": False,
            "link_sales_foreign": False,
            "link_oss_threshold_exceeded": False,
        }
        module, level, url_top, url_content, kind = conn.execute(
            """SELECT module, stats_level, payload->>'url', payload->'content'->'link'->>'url',
                      payload->>'type' FROM qr_items WHERE slug='AAA'"""
        ).fetchone()
        assert (module, level, kind) == ("link", "none", "link")
        assert url_top == url_content == "https://example.test/listino"

        conn.execute("INSERT INTO users (email, role, display_name) VALUES ('b@example.test', 'business', 'Bar')")
        with pytest.raises(psycopg.errors.CheckViolation):
            conn.execute("INSERT INTO users (email, role) VALUES ('c@example.test', 'xyz')")
        with pytest.raises(psycopg.errors.CheckViolation):
            conn.execute("UPDATE qr_items SET stats_level='everything' WHERE slug='AAA'")
        for table in ("qr_scan_daily", "billing_profiles", "abuse_reports"):
            assert conn.execute("SELECT to_regclass(%s)", (table,)).fetchone()[0] == table
        columns = [r[0] for r in conn.execute(
            "SELECT column_name FROM information_schema.columns WHERE table_name='qr_scan_daily' ORDER BY ordinal_position"
        ).fetchall()]
        assert columns == ["qr_item_id", "day", "hour", "device", "lang", "scans"]
