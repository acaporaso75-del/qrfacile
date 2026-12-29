"""Pagine di amministrazione, studio e supporto: esiti chiari e dati salvati davvero.

Le prove con il database usano lo schema temporaneo e il finto SMTP di test_print_send_and_files.
"""
from __future__ import annotations

import re
import time
from concurrent.futures import ThreadPoolExecutor
from html import unescape
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import parse_qs, quote, urlsplit

import psycopg
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from psycopg import sql
from test_print_send_and_files import ADMIN, OTHER, OWNER, STUDIO, area, mailbox, send  # noqa: F401

from qrfacile_app import (
    admin_credits_ui, admin_payouts_ui, ai_registry_ui, auth_core, dashboard_ui, invitation_management_ui, legal_pages,
    retro_label, retro_ui, studio_payout_ui, wine_images_ui,
)

SQL = Path(__file__).resolve().parents[1] / "sql"


def words(html):
    html = re.sub(r"(?s)<(style|script)\b.*?</\1>", " ", html)
    return re.sub(r"\s+", " ", unescape(re.sub(r"(?s)<[^>]+>", " ", html)))


def outcome(response):
    """Messaggio mostrato dopo il rinvio: (nome del parametro, testo)."""
    assert response.status_code == 303, response.text
    query = parse_qs(urlsplit(response.headers["location"]).query)
    return {name: query[name][0] for name in ("msg", "err") if name in query}


@pytest.fixture
def pages(area):  # noqa: F811
    for module in (admin_credits_ui, admin_payouts_ui, studio_payout_ui, wine_images_ui):
        area.client.app.include_router(module.router)
    # commission_ledger non ha una migrazione nel repository: colonne ricavate dalle query dell'app.
    area.db.execute("""
        CREATE TABLE commission_ledger(studio_user_id bigint, amount_eur numeric, status text);
        CREATE TABLE payout_requests(id bigserial PRIMARY KEY, studio_user_id bigint, amount_eur numeric, iban text,
            beneficiary text, status text, requested_at timestamptz DEFAULT now(), decided_at timestamptz,
            paid_at timestamptz, admin_note text);
        CREATE TABLE wine_assets(id bigserial PRIMARY KEY, wine_id bigint, kind text, img_original text,
            img_optimized text, img_thumb text, updated_at bigint);
    """)
    area.db.execute((SQL / "2026_payout_commission_link.sql").read_text(encoding="utf-8"))
    return area


# ---------------------------------------------------------------- amministrazione

@pytest.mark.integration
def test_payout_page_keeps_the_admin_menu(pages):
    pages.actor.value = ADMIN
    html = pages.client.get("/admin/payouts").text
    assert 'class="sidebarUserEmail">prova@example.invalid<' in html
    assert 'href="/admin/override-requests" class="navItem"' in html


def credit_moves(pages):
    return pages.db.execute("SELECT credit_type, delta FROM credit_ledger WHERE reason LIKE 'admin%%' ORDER BY id").fetchall()


def move_credits(pages, kind, amount):
    return pages.client.post("/admin/credits/load", data={"target_user_id": 1, "credit_type": kind, "delta": amount})


@pytest.mark.integration
def test_admin_cannot_take_more_credits_than_available(pages):
    pages.actor.value = ADMIN
    assert "err" not in outcome(move_credits(pages, "generic", 2))
    for kind, left in (("wine", 5), ("generic", 2)):
        refused = move_credits(pages, kind, -(left + 1))
        message = outcome(refused)
        assert "msg" not in message
        assert f"disponibili: {left}" in message["err"] and "Nessun movimento salvato" in message["err"]
        assert urlsplit(refused.headers["location"]).query.startswith("q=1&")
    assert credit_moves(pages) == [("generic", 2)]
    for kind, left in (("wine", 5), ("generic", 2)):
        assert "err" not in outcome(move_credits(pages, kind, -left))
    assert credit_moves(pages) == [("generic", 2), ("wine", -5), ("generic", -2)]


@pytest.mark.integration
def test_ai_registry_saves_updates_and_lists(local_test_database_url, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", local_test_database_url)
    monkeypatch.setattr(ai_registry_ui, "require_csrf_or_same_origin", lambda *_: None)
    monkeypatch.setattr(auth_core, "get_current_user", lambda _request: {"id": 5, "role": "admin", "email": "d@example.invalid"})
    app = FastAPI()
    app.include_router(ai_registry_ui.router)
    form = {"system_key": "prova_registro", "name": "Prova", "description": "d", "provider": "finto", "model": "m1",
            "intended_purpose": "testi", "human_oversight_procedure": "controllo di una persona",
            "human_oversight_required": "on"}
    with psycopg.connect(local_test_database_url, autocommit=True) as db:
        db.execute("CREATE SCHEMA IF NOT EXISTS public")
        db.execute("DROP TABLE IF EXISTS public.ai_system_registry")
        db.execute((SQL / "2026_ai_system_registry.sql").read_text(encoding="utf-8"))
        try:
            with TestClient(app, follow_redirects=False) as client:
                for changes in ({"input_data_categories": "testo, immagini", "output_categories": "testo"}, {"model": "m2"}):
                    assert client.post("/admin/compliance/ai-systems", data={**form, **changes}).status_code == 303
                    row, = db.execute("""SELECT model, input_data_categories, output_categories, metadata
                                         FROM ai_system_registry""").fetchall()
                    kinds = (["testo", "immagini"], ["testo"]) if "model" not in changes else ([], [])
                    assert row == (changes.get("model", "m1"), *kinds, {"source": "admin_ui", "schema_version": 1})
                assert "finto / m2" in client.get("/admin/compliance/ai-systems").text
        finally:
            db.execute("DROP TABLE IF EXISTS public.ai_system_registry")


# ---------------------------------------------------------------- studio

@pytest.mark.integration
def test_requested_total_always_matches_the_commissions(pages, local_test_database_url):
    pages.actor.value = STUDIO
    pages.db.execute("""INSERT INTO commission_ledger VALUES
        (3,150.50,'available'),(3,99.50,'available'),(3,40,'maturing'),(7,500,'available')""")
    schema = pages.db.execute("SELECT current_schema()").fetchone()[0]

    def ask(_):
        return outcome(pages.client.post("/studio/request-payout", data={"iban": "IBAN-DI-PROVA", "beneficiary": "Studio"}))

    # Le due richieste usano due connessioni dell'app; la terza le tiene ferme finche' sono arrivate entrambe.
    with ThreadPoolExecutor(max_workers=2) as pool:
        with psycopg.connect(local_test_database_url) as gate:
            gate.execute(sql.SQL("LOCK TABLE {}.payout_requests IN SHARE ROW EXCLUSIVE MODE").format(
                sql.Identifier(schema)))
            answers = [pool.submit(ask, n) for n in range(2)]
            deadline = time.monotonic() + 15
            while time.monotonic() < deadline:
                waiting = pages.db.execute("""SELECT count(*) FROM pg_stat_activity
                    WHERE datname=current_database() AND wait_event_type='Lock'""").fetchone()[0]
                if waiting == 2:
                    break
                time.sleep(0.05)
            assert waiting == 2
        messages = [answer.result(timeout=30) for answer in answers]
    assert sorted(messages, key=str) == [{"err": "Soglia non raggiunta"}, {"msg": "Richiesta inviata"}]
    assert [float(r[0]) for r in pages.db.execute("SELECT amount_eur FROM payout_requests").fetchall()] == [250.0]
    assert pages.db.execute("SELECT studio_user_id, status FROM commission_ledger ORDER BY amount_eur").fetchall() == [
        (3, "maturing"), (3, "requested"), (3, "requested"), (7, "available")]


@pytest.mark.integration
def test_request_below_the_minimum_changes_nothing(pages):
    pages.actor.value = STUDIO
    pages.db.execute("INSERT INTO commission_ledger VALUES (3,199.99,'available')")
    answer = pages.client.post("/studio/request-payout", data={"iban": "IBAN-DI-PROVA", "beneficiary": "Studio"})
    assert outcome(answer) == {"err": "Soglia non raggiunta"}
    assert pages.db.execute("SELECT status FROM commission_ledger").fetchall() == [("available",)]
    assert pages.db.execute("SELECT count(*) FROM payout_requests").fetchone() == (0,)


@pytest.mark.integration
@pytest.mark.parametrize("actor, allowed, shown", [(OWNER, True, True), (STUDIO, True, True), (STUDIO, False, False)])
def test_images_page_offers_the_qr_only_to_who_can_download_it(pages, actor, allowed, shown):
    pages.db.execute("UPDATE label_collaborators SET can_export=%s", (allowed,))
    pages.actor.value = actor
    assert (pages.client.get("/app/wine/71/export").status_code == 200) is shown
    page = pages.client.get("/app/wine/71/images")
    assert page.status_code == 200
    assert ('href="/app/wine/71/export"' in page.text) is shown
    assert ("Scarica il QR" in words(page.text)) is shown
    assert ("chiedi il permesso alla cantina" in words(page.text)) is not shown


# ---------------------------------------------------------------- invio alla tipografia

@pytest.mark.integration
def test_print_form_opens_and_confirms_the_send(area, mailbox):  # noqa: F811
    form = area.client.get("/app/print/send?slug=originale&back=/app/labels/search")
    assert form.status_code == 200
    assert 'action="/app/print/send"' in form.text and 'class="sidebarUserEmail"' in form.text
    assert "Email inviata" not in form.text
    sent = send(area, back="/app/labels/search")
    assert sent.status_code == 303 and len(mailbox.messages) == 1
    assert "tipografia@example.it" not in sent.headers["location"]
    done = area.client.get(sent.headers["location"])
    assert done.status_code == 200 and "Email inviata alla tipografia" in words(done.text)
    assert 'href="/app/labels/search"' in done.text
    assert 'action="/app/print/send"' not in done.text


@pytest.mark.integration
@pytest.mark.parametrize("back", ["https://example.org/x", "//example.org/x", "javascript:alert(1)"])
def test_print_pages_only_go_back_inside_the_site(area, mailbox, back):  # noqa: F811
    pages = (area.client.get("/app/print/send", params={"slug": "originale", "back": back}),
             area.client.get(send(area, back=back).headers["location"]),
             area.client.get("/app/print/send", params={"slug": "originale", "back": back, "sent": "1"}))
    for page in pages:
        assert page.status_code == 200
        assert "example.org" not in page.text and "javascript:" not in page.text


@pytest.mark.integration
def test_print_form_without_a_label_explains_where_to_start(area):  # noqa: F811
    page = area.client.get("/app/print/send")
    assert page.status_code == 200 and 'href="/app/labels/search"' in page.text


@pytest.mark.integration
def test_confirmation_is_only_for_who_can_send(area):  # noqa: F811
    area.actor.value = OTHER
    assert area.client.get("/app/print/send?slug=originale&sent=1").status_code == 403


@pytest.mark.integration
def test_failed_send_never_shows_the_confirmation(area, mailbox):  # noqa: F811
    mailbox.error = OSError("finto guasto")
    assert send(area).status_code == 503


# ---------------------------------------------------------------- inviti

@pytest.mark.parametrize("route, service, good", [
    ("/app/settings/studios/invite", "create_invite", "Invito inviato allo studio"),
    ("/app/settings/studios/invites/abc/resend", "resend_invite", "Invito reinviato"),
])
@pytest.mark.parametrize("delivered", [True, False])
def test_invite_outcome_says_if_the_email_left(monkeypatch, route, service, good, delivered):
    module = invitation_management_ui
    monkeypatch.setattr(module, "require_csrf_or_same_origin", lambda *_: None)
    monkeypatch.setattr(module, "require_any_role", lambda *_a, **_k: {"id": 1, "role": "winery"})
    monkeypatch.setattr(module, "_winery_id", lambda _user: 11)
    monkeypatch.setattr(module, "write_audit_event", lambda **_k: None)
    monkeypatch.setattr(module, service, lambda **_k: {"id": 1, "email_sent": delivered})
    app = FastAPI()
    app.include_router(module.router)
    with TestClient(app, follow_redirects=False) as client:
        message = outcome(client.post(route, data={"studio_email": "s@example.invalid"}))
    if delivered:
        assert message == {"msg": good}
    else:
        assert set(message) == {"err"}
        assert "email non è partita" in message["err"] and "Reinvia" in message["err"]


# ---------------------------------------------------------------- supporto e cruscotto

def support(query=""):
    app = FastAPI()
    app.include_router(legal_pages.router)
    with TestClient(app) as client:
        return client.get(f"/support{query}").text


def mail_links(html):
    return [unescape(link) for link in re.findall(r'href="(mailto:info@enolab\.it[^"]*)"', html)]


KNOWN_REQUESTS = [
    "Pacchetto Studio multi-cantina", "Preventivo retroetichetta",
    *(f"Preventivo retroetichetta - {package[0]}" for package in retro_label.PACKAGES.values()),
    *(f"Retroetichetta - {data[0]}" for key, data in retro_ui.BEVERAGES.items() if key != "vino"),
]


@pytest.mark.parametrize("request_name", KNOWN_REQUESTS)
def test_support_recognises_the_requests_the_site_links_to(request_name):
    html = support(f"?subject={quote(request_name)}")
    assert f"Richiesta: {request_name}" in words(html)
    assert set(mail_links(html)) == {f"mailto:info@enolab.it?subject=QRFacile%20-%20{quote(request_name)}"}


def test_every_subject_linked_by_the_app_is_known():
    linked = set()
    for file in (SQL.parent / "qrfacile_app").rglob("*.py"):
        linked |= set(re.findall(r"/support\?subject=([^\"'{}]+)", file.read_text(encoding="utf-8")))
    assert linked and {re.sub("%20", " ", name) for name in linked} <= set(KNOWN_REQUESTS)


@pytest.mark.parametrize("query", ["", "?subject=", "?subject=Paga%20subito%20qui", "?subject=%3Cb%3Eciao%3C/b%3E"])
def test_support_ignores_any_other_request(query):
    html = support(query)
    assert html == support()
    assert "Richiesta:" not in words(html)
    assert set(mail_links(html)) == {"mailto:info@enolab.it?subject=QRFacile%20-%20Assistenza"}


def test_first_wine_guide_says_to_save_each_step():
    text = words(dashboard_ui._first_wine_checklist([], 0, "winery"))
    assert "si salva da solo" not in text
    assert "Premi Salva a ogni passo" in text


def test_published_wine_without_a_page_code_is_never_offered_for_publication():
    row = SimpleNamespace(wine_id=1, wine_name="Rosso", winery_name="Cantina", status="attiva", slug="", ingredient_count=1,
                          allergen_count=1, nutrition_ok=True, recycle_count=1, front_thumb="a", back_thumb="a")
    assert "Pubblica pagina ufficiale" not in dashboard_ui._primary_lot_cta(vars(row), "winery")
    assert "Pubblica pagina ufficiale" not in dashboard_ui._next_step([vars(row)], "winery")
