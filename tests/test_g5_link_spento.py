"""Con QRFacile Link spento nessun invito porta a una pagina che non c'è; acceso, gli inviti restano quelli di prima."""
from __future__ import annotations

from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import FastAPI, HTTPException, Request
from fastapi.testclient import TestClient

from qrfacile_app import (
    ai_bindings, auth_routes, billing_ui, landing_routes, module_plan_ui, paypal_ui, pricing_config, smartcard_trial,
)
from qrfacile_app.modules import switches
from qrfacile_app.modules.link import register_ui


@pytest.fixture
def link(monkeypatch):
    def set_to(on, sales=True):
        state = {"link": on, "link_sales_it": sales}
        monkeypatch.setattr(switches, "is_enabled", lambda key: state.get(key, True))
        monkeypatch.setattr(register_ui, "is_enabled", switches.is_enabled)

    return set_to


@pytest.mark.parametrize("path", ["/app/link", "/app/link/new?kind=minipage", "/app/link/7/preview"])
@pytest.mark.parametrize("role, home", [("business", "/app/start"), ("studio", "/app/start"), ("winery", "/app/dashboard")])
def test_after_login_a_closed_link_page_becomes_the_home(link, path, role, home):
    link(False)
    assert auth_routes.reachable_landing(role, path) == home
    assert auth_routes.reachable_landing("admin", path) == path
    assert auth_routes.reachable_landing(role, "/app/linked") == "/app/linked"
    link(True)
    assert auth_routes.reachable_landing(role, path) == path


class Pages:
    """A published mini page of this owner; plans are not involved."""

    def execute(self, query, _params):
        self.rows = [{"slug": "xx", "title": "Pagina", "design_id": 19}] if "ai_page_bindings" in query else [{"id": 4}]
        return self

    def fetchall(self):
        return self.rows

    def fetchone(self):
        return self.rows[0]


@pytest.mark.parametrize("on, role, offered", [(True, "business", True), (False, "business", False), (False, "admin", True)])
def test_ai_page_offers_only_link_pages_that_open(monkeypatch, link, on, role, offered):
    link(on)
    monkeypatch.setattr(ai_bindings, "production", lambda: False)
    monkeypatch.setattr(ai_bindings, "render", lambda *a: "")
    monkeypatch.setattr("qrfacile_app.ai_studio.csrf_input", lambda _request: "")
    request = Request({"type": "http", "method": "GET", "path": "/", "query_string": b"", "headers": []})
    request.state._auth_user = {"id": 23, "role": role}
    html = ai_bindings.controls(request, Pages(), "link", 23, {"id": 19}, {"id": 19})
    assert ("/app/link/new" in html) is offered
    assert ('href="/app/link/4/qr.png"' in html) is offered
    assert ("QRFacile Link non è attivo in questo momento" in html) is not offered


@pytest.mark.parametrize("on", [True, False])
def test_smartcard_invitation(link, on):
    link(on)
    html = smartcard_trial.hero()
    assert ('href="/register-business"' in html) is on
    for path in ("/register-winery", "/register-studio"):
        assert (f'href="{path}"' in html) is not on


@pytest.mark.parametrize("page", [landing_routes.home, landing_routes.link_home])
def test_public_pages_do_not_invite_when_off(monkeypatch, link, page):
    """The gallery needs Link on: with only Link off the home does not show it."""
    for name in ("QRFACILE_SHOWCASE", "QRFACILE_VCARD_CUSTOMERS", "QRFACILE_VCARD_PILOT", "QRFACILE_MARKETING",
                 "QRFACILE_SMARTCARD_TRIAL"):
        monkeypatch.setenv(name, "1")
    monkeypatch.setenv("QRFACILE_MARKETING_START", "2026-01-01T10:00:00+00:00")
    monkeypatch.setenv("APP_ENV", "staging")
    request = Request({"type": "http", "method": "GET", "scheme": "https", "path": "/", "query_string": b"modulo=vcard",
                       "headers": [(b"host", b"example.invalid")], "app": SimpleNamespace(state=SimpleNamespace())})
    link(True)
    assert "/register-business" in page(request).body.decode()
    link(False)
    html = page(request).body.decode()
    assert "/register-business" not in html and "qrGallery" not in html


def test_business_registration_explains_when_off(link):
    app = FastAPI()
    app.include_router(register_ui.router)
    client = TestClient(app, follow_redirects=False)
    link(False)
    page = client.get("/register-business")
    assert page.status_code == 200 and "<form" not in page.text and "noindex" in page.text
    assert "QRFacile Link non è attivo in questo momento" in page.text
    for path in ("/register-winery", "/register-studio", "/support"):
        assert f'href="{path}"' in page.text
    sent = client.post("/register-business", data=dict(
        email="bar@example.test", password="x", password_confirm="x", business_name="Bar"))
    assert (sent.status_code, sent.headers["location"]) == (303, "/register-business")


class Cursor:
    def __init__(self, **found):
        self.found = found

    def execute(self, query, _params=None):
        self.row = next((row for name, row in self.found.items() if name in query), None)

    def fetchone(self):
        return self.row

    def cursor(self, **_kwargs):
        return nullcontext(self)


COMPANY = dict(customer_type="company", country="IT", name="Ditta", vat_number="12345678903", sdi="ABC1234",
               address="Via Uno 1", postcode="82100", city="Benevento", province="BN")
OPEN = {"module_switches": {"n": 2}, "legal_acceptances": {"n": 2}, "billing_profiles": COMPANY}


@pytest.mark.parametrize("sku, change, expected", [
    ("link", {}, ""),
    ("link", {"billing_profiles": None}, ""),  # the checkout asks for the missing data
    ("link", {"module_switches": {"n": 1}}, "Vendite Link non attive"),
    ("link", {"legal_acceptances": {"n": 0}}, 'href="/app/link"'),
    ("menu", {"module_switches": {"n": 0}, "legal_acceptances": {"n": 0}}, ""),
    ("menu", {"billing_profiles": {**COMPANY, "country": "FR"}}, "imprese con sede in Italia"),
    ("menu", {"billing_profiles": {**COMPANY, "customer_type": "private", "fiscal_code": "RSSMRA80A01A783X"}},
     "imprese con sede in Italia"),
])
def test_plan_says_why_the_checkout_would_refuse(monkeypatch, link, sku, change, expected):
    link(True)
    monkeypatch.setenv("PAYPAL_MODE", "live")
    monkeypatch.setattr(paypal_ui, "PAYPAL_WEBHOOK_ID", "prova")
    monkeypatch.setattr(paypal_ui.pass_checkout, "checkout_enabled", lambda mode: True)
    reason = module_plan_ui.refusal(Cursor(**{**OPEN, **change}), 5, sku)
    assert expected in reason and bool(reason) == bool(expected)


def test_plan_without_payment_notices(monkeypatch, link):
    link(True)
    monkeypatch.setenv("PAYPAL_MODE", "live")
    monkeypatch.setattr(paypal_ui, "PAYPAL_WEBHOOK_ID", "")
    with pytest.raises(HTTPException):
        paypal_ui._live_checkout_gate(Cursor(**OPEN), "pass_menu", 5)
    for sku in ("menu", "link"):
        reason = module_plan_ui.refusal(Cursor(**OPEN), 5, sku)
        assert "acquisto online ora non è disponibile" in reason and 'href="/support"' in reason
        assert "Live" not in reason and "/app/link" not in reason


class Broken(Cursor):
    def execute(self, query, _params=None):
        raise RuntimeError("ditta-segreta@example.test")


def test_a_failed_check_keeps_the_plans_page_open(monkeypatch, link, caplog):
    link(True)
    monkeypatch.setenv("CSRF_SECRET", "c" * 32)
    pages = [nullcontext(SimpleNamespace(execute=lambda *a: SimpleNamespace(fetchall=lambda: []))), nullcontext(Broken())]
    monkeypatch.setattr(module_plan_ui, "pg", lambda: pages.pop(0))
    monkeypatch.setattr(module_plan_ui, "owner", lambda request: 5)
    monkeypatch.setattr(module_plan_ui, "checkout_enabled", lambda mode: True)
    monkeypatch.setenv("PAYPAL_MODE", "sandbox")
    app = FastAPI()
    app.include_router(module_plan_ui.router)
    page = TestClient(app).get("/app/piani?sku=menu")
    assert page.status_code == 200 and "Piani mensili" in page.text
    assert "Acquisti temporaneamente non disponibili." in page.text and "data-paypal-submit" not in page.text
    monkeypatch.setenv("PAYPAL_MODE", "live")
    monkeypatch.setattr(paypal_ui, "PAYPAL_WEBHOOK_ID", "prova")
    assert billing_ui._link_refusal(Broken(), 5, "business") == "Acquisti temporaneamente non disponibili."
    assert "RuntimeError" in caplog.text and caplog.text.count("non riuscito") == 2
    assert "ditta-segreta" not in caplog.text


@pytest.mark.parametrize("change, sales, hook, expected", [
    ({}, True, "prova", ""),
    ({"module_switches": {"n": 1}}, False, "prova", "Vendite Link non attive"),
    ({"legal_acceptances": {"n": 0}}, True, "prova", 'href="/app/link"'),
    ({}, True, "", "acquisto online ora non è disponibile"),
])
@pytest.mark.parametrize("role", ["business", "winery", "studio", "admin"])
def test_link_pack_says_why_the_checkout_would_refuse(monkeypatch, link, role, change, sales, hook, expected):
    """The reason comes from the checkout itself, so page and payment cannot disagree."""
    link(True, sales)
    monkeypatch.setenv("PAYPAL_MODE", "live")
    monkeypatch.setattr(paypal_ui, "PAYPAL_WEBHOOK_ID", hook)
    cur = Cursor(**{**OPEN, **change})
    reason = billing_ui._link_refusal(cur, 5, role)
    if role == "admin" and "legal_acceptances" in change:
        expected = "account amministratore"  # an admin never sees the conditions, so there is no link to them
    assert expected in reason and bool(reason) == bool(expected)
    monkeypatch.setattr(paypal_ui, "_live_checkout_gate", lambda *a: None)
    assert billing_ui._link_refusal(cur, 5, role) == ""


@pytest.mark.parametrize("role, refused", [("business", True), ("winery", False), ("studio", False), ("admin", False)])
def test_sandbox_refuses_only_companies_while_sales_are_off(monkeypatch, link, role, refused):
    link(True, sales=False)
    monkeypatch.setenv("PAYPAL_MODE", "sandbox")
    assert bool(billing_ui._link_refusal(Cursor(), 5, role)) is refused


def test_reason_replaces_only_the_link_form(monkeypatch, link):
    link(True)
    monkeypatch.setenv("CSRF_SECRET", "c" * 32)
    request = Request({"type": "http", "method": "GET", "path": "/app/billing", "query_string": b"",
                       "headers": [(b"cookie", b"session_token=prova")]})
    pack = pricing_config.get_purchase_pack("generic_10")
    assert "<form" in billing_ui._pack_card(request, "generic_10", pack)
    html = billing_ui._pack_card(request, "generic_10", pack, refusal="Motivo.")
    assert "Motivo." in html and "<form" not in html and pack["price"] in html


def test_example_page_invites_everyone_truthfully():
    """The page is a plain file: the same words must hold with Link on and off."""
    html = (Path(__file__).resolve().parents[1] / "static/scopri/vcard.html").read_text(encoding="utf-8")
    assert '<a href="/register-business">Scopri come registrarti</a>' in html
    assert "Registrati come azienda" not in html
