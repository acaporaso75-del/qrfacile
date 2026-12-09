"""Printed QR codes must keep working across releases."""
from __future__ import annotations

import json
import os
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from threading import Thread
from urllib.parse import urlsplit

import psycopg
import pytest

from qrfacile_app import main
from scripts import check_historic_qr as chk

ROOT = Path(__file__).resolve().parents[1]


def test_legacy_router_for_old_printed_qr_is_mandatory():
    assert "qrfacile_app.legacy_routes" in main.MANDATORY_ROUTERS


def test_wine_page_shown_as_not_published_counts_as_broken():
    assert chk.classify_wine_page(200, "<h1>Aglianico</h1>") == "ok"
    assert chk.classify_wine_page(200, "<div class='h1'>Etichetta non ancora pubblicata</div>") == "shown_as_not_published"
    assert chk.classify_wine_page(404, "") == "http_404"
    assert chk.classify_legacy_page(200, "<p>Vino</p>") == "ok"
    assert chk.classify_legacy_page(200, "Contenuto legacy importato non disponibile") == "empty_content"


def test_application_route_segments_include_new_pages():
    segments = chk.application_first_segments()
    for name in ("app", "e", "wine", "pricing", "login"):
        assert name in segments
    assert "{legacy_slug}" not in segments


def test_run_reports_collisions_nested_paths_and_broken_pages(monkeypatch):
    pages = {
        "http://x/vecchio-vino": (200, "<p>ok</p>"),
        "http://x/e/AAA?lang=it": (200, "<h1>Vino</h1>"),
        "http://x/e/AAA?lang=en": (200, "<h1>Wine</h1>"),
        "http://x/e/BBB?lang=it": (200, "Etichetta non ancora pubblicata"),
        "http://x/e/BBB?lang=en": (200, "Etichetta non ancora pubblicata"),
    }
    monkeypatch.setattr(chk, "_fetch", lambda url, timeout: pages.get(url, (404, "")))
    report = chk.run(
        "http://x/",
        5,
        legacy=[{"slug": "vecchio-vino"}, {"slug": "wine"}, {"slug": "cantina/rosso"}],
        wines=[{"slug": "AAA", "wine_id": 1}, {"slug": "BBB", "wine_id": 2}],
        app_segments={"wine", "app"},
    )
    outcomes = {row["slug"]: row["outcome"] for row in report["legacy"]}
    assert outcomes == {
        "vecchio-vino": "ok",
        "wine": "collides_with_app_route",
        "cantina/rosso": "nested_path_not_served",
    }
    assert [row["it"] for row in report["wine"]] == ["ok", "shown_as_not_published"]
    assert report["summary"] == {
        "legacy_total": 3, "legacy_broken": 2, "wine_total": 2, "wine_broken": 1,
        "wine_data_to_complete": 0, "ok": False,
    }


def _database_url() -> str:
    url = os.getenv("QRFACILE_TEST_DATABASE_URL", "").strip()
    if not url:
        pytest.skip("QRFACILE_TEST_DATABASE_URL non configurata")
    parsed = urlsplit(url)
    if parsed.hostname not in {"localhost", "127.0.0.1", "::1"} or not parsed.path.lstrip("/").startswith("qrfacile_test_"):
        pytest.fail("Solo database di test locali")
    return url


@pytest.mark.integration
def test_load_slugs_reads_only_active_pages_and_published_wines():
    url = _database_url()
    with psycopg.connect(url, autocommit=True) as conn:
        conn.execute("DROP SCHEMA public CASCADE")
        conn.execute("CREATE SCHEMA public")
        conn.execute(
            """
            CREATE TABLE legacy_pages (id serial PRIMARY KEY, slug text, title text, active boolean);
            CREATE TABLE qr_items (id serial PRIMARY KEY, slug text, status text);
            CREATE TABLE qr_wines (id serial PRIMARY KEY, qr_item_id int);
            INSERT INTO legacy_pages (slug, title, active) VALUES ('vecchio', 'Vecchio', TRUE), ('spento', 'Spento', FALSE);
            INSERT INTO qr_items (slug, status) VALUES ('AAA', 'attiva'), ('BBB', 'bozza');
            INSERT INTO qr_wines (qr_item_id) VALUES (1), (2);
            """
        )
    legacy, wines = chk.load_slugs(url)
    assert [row["slug"] for row in legacy] == ["vecchio"]
    assert [row["slug"] for row in wines] == ["AAA"]


def test_page_with_continuity_notice_works_but_is_listed_to_complete(monkeypatch):
    body = "<h1>Vino</h1> Alcune informazioni di questa etichetta sono in aggiornamento da parte del produttore."
    assert chk.classify_wine_page(200, body) == "ok_data_being_updated"
    monkeypatch.setattr(chk, "_fetch", lambda url, timeout: (200, body))
    report = chk.run("http://x", 5, legacy=[], wines=[{"slug": "DBN7MEVG", "wine_id": 1}], app_segments=set())
    assert report["summary"]["ok"] is True
    assert report["summary"]["wine_data_to_complete"] == 1


def test_published_qr_is_never_hidden_by_the_stricter_gate():
    source = (ROOT / "qrfacile_app" / "public.py").read_text(encoding="utf-8")
    assert 'continuity_notice = not preview and not _public_gate_allows(status, public_missing, compliance_report)' in source
    assert 'if continuity_notice and status != "attiva":' in source
    assert "in aggiornamento da parte del produttore" in source
    assert "being updated by the producer" in source


def test_historic_check_includes_link_codes(monkeypatch):
    destination = "https://negozio.example.test/catalogo à?rif=prova"
    direct = {"content_type": "link", "destination": destination}
    responses = {
        "http://x/d/LNK1": (302, "https://negozio.example.test/catalogo%20%C3%A0?rif=prova"),
        "http://x/d/LNK2": (200, ""),
        "http://x/d/LNK3": (404, ""),
        "http://x/d/LNK4": (302, "/login"),
        "http://x/d/LNK5": (200, ""),
        "http://x/d/LNK6": (302, ""),
        "http://x/d/LNK7": (302, "https://negozio.example.test/altro"),
    }
    monkeypatch.setattr(chk, "_fetch_link_response", lambda url, timeout: responses[url])
    links = [
        {"slug": "LNK1", **direct}, {"slug": "LNK2", "content_type": "pdf"}, {"slug": "LNK3", **direct},
        {"slug": "LNK4", **direct}, {"slug": "LNK5", **direct}, {"slug": "LNK6", **direct},
        {"slug": "LNK7", "content_type": "link", "destination": None},
    ]
    report = chk.run("http://x", 5, legacy=[], wines=[], app_segments=set(),
                     links=links)
    assert [row["outcome"] for row in report["link"]] == [
        "ok", "ok", "http_404", "incorrect_redirect_destination", "expected_redirect",
        "missing_redirect_location", "invalid_saved_destination",
    ]
    assert report["summary"]["link_total"] == 7 and report["summary"]["link_broken"] == 5
    assert report["summary"]["ok"] is False
    assert all(set(row) == {"slug", "outcome"} for row in report["link"])
    assert "negozio.example.test" not in json.dumps(report) and "/login" not in json.dumps(report)
    clean = chk.run("http://x", 5, legacy=[], wines=[], app_segments=set(), links=links[:2])
    assert clean["summary"]["ok"] is True


def test_link_http_probe_reads_location_without_opening_it():
    requested = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            requested.append(self.path)
            self.send_response(302 if self.path == "/d/DEMO" else 200)
            if self.path == "/d/DEMO":
                self.send_header("Location", f"http://127.0.0.1:{self.server.server_port}/target")
            self.end_headers()

        def log_message(self, _format, *args):
            pass

    with HTTPServer(("127.0.0.1", 0), Handler) as server:
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            base_url = f"http://127.0.0.1:{server.server_port}"
            assert chk._fetch_link_response(f"{base_url}/d/DEMO", 2) == (302, f"{base_url}/target")
        finally:
            server.shutdown()
            worker.join(timeout=2)
    assert requested == ["/d/DEMO"]


@pytest.mark.integration
def test_load_link_slugs_reads_active_link_and_beta_rows():
    url = _database_url()
    with psycopg.connect(url, autocommit=True) as conn:
        conn.execute("DROP SCHEMA public CASCADE")
        conn.execute("CREATE SCHEMA public")
        conn.execute(
            """
            CREATE TABLE qr_items (
                id serial PRIMARY KEY, slug text, status text, qr_type text, module text, payload jsonb
            );
            INSERT INTO qr_items (slug, status, qr_type, module, payload) VALUES
              ('BETA', 'attiva', 'external', NULL, '{"url":"https://beta.example.test/"}'),
              ('NEW', 'attiva', 'external', 'link',
                '{"type":"link","url":"https://old.example.test/","content":{"link":{"url":"https://new.example.test/"}}}'),
              ('PDF', 'attiva', 'external', 'link', '{"type":"pdf","url":"https://old.example.test/"}'),
              ('DRAFT', 'bozza', 'external', 'link', '{}'), ('WINE', 'attiva', 'wine', NULL, '{}');
            """
        )
    assert chk.load_link_slugs(url) == [
        {"slug": "BETA", "content_type": "link", "destination": "https://beta.example.test/"},
        {"slug": "NEW", "content_type": "link", "destination": "https://new.example.test/"},
        {"slug": "PDF", "content_type": "pdf", "destination": None},
    ]
