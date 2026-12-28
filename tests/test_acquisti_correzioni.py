"""Acquisti: fattura dei servizi, messaggi dopo PayPal, ritorno dopo il login, dati fattura. Tutto simulato."""
from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

import pytest
from fastapi import FastAPI, HTTPException, Request

from qrfacile_app import auth_core, paypal_ui
from qrfacile_app.services import invoice_handoff
from tests.test_billing_paypal_checkout import _ProviderResponse, _request
from tests.test_link_checkout_invoice import DE_COMPANY, IT_PRIVATE, _install, _order_insert, _start
from tests.test_pass_checkout import order_for

SERVICES = [("assistenza_start", 7900, 6475, 1425), ("assistenza_completa", 14900, 12213, 2687),
            ("assistenza_continuativa", 120000, 98361, 21639)]
COMPANY = {"customer_type": "company", "country": "IT", "name": "Cantina Prova", "vat_number": "12345678903",
           "sdi": "ABC1234", "address": "Via Test 1", "postcode": "82100", "city": "Benevento", "province": "BN"}


def _query(response):
    parts = urlsplit(response.headers.get("location") or response.headers["Location"])
    return parts.path, {key: values[0] for key, values in parse_qs(parts.query).items()}


# --- Servizi assistiti -----------------------------------------------------

@pytest.mark.parametrize("pack,gross,net,vat", SERVICES)
def test_service_order_freezes_the_invoice_data_at_the_same_price(monkeypatch, pack, gross, net, vat):
    state = _install(monkeypatch, switches={}, profile=COMPANY, role="studio")
    assert _start(pack).headers["location"].startswith("https://www.sandbox.paypal.com/")
    params = _order_insert(state)
    snapshot = json.loads(next(p for p in params if isinstance(p, str) and p.startswith("{")))
    assert gross in params
    assert (snapshot["net_cents"], snapshot["vat_cents"], snapshot["gross_cents"]) == (net, vat, gross)
    assert snapshot["wine_credits"] == snapshot["generic_credits"] == 0
    assert state["posts"][0][1]["json"]["purchase_units"][0]["amount"]["value"] == f"{gross / 100:.2f}"

    order = {"id": 77, "pack": pack, "status": "paid", "paid_at": 1_800_000_000, "amount_cents": gross,
             "payment_environment": "sandbox", "paypal_capture_id": "CAP", "commercial_snapshot": snapshot}
    data = invoice_handoff.invoice_data(order)
    assert data["customer"]["vat"] == "12345678903" and data["gross_cents"] == gross
    assert snapshot["name"] in data["description"] and "0 QR" not in data["description"]
    assert data["row_code"] not in ("QRFACILE-LINK", "QRFACILE-WINE")
    assert f"<Total>{gross / 100:.2f}</Total>" in invoice_handoff.build_easyfatt_xml(data).decode()


def test_service_without_invoice_data_asks_for_them_first(monkeypatch):
    state = _install(monkeypatch, switches={}, profile=None, role="studio")
    path, query = _query(_start("assistenza_start"))
    assert path == "/app/billing-profile" and query["next"] == "/app/billing" and query["err"]
    assert not state["posts"] and not any("INSERT INTO orders" in sql for sql, _ in state["queries"])


def test_service_price_never_changes_for_a_foreign_customer(monkeypatch):
    state = _install(monkeypatch, switches={"link_sales_foreign": True}, profile=DE_COMPANY, role="studio")
    path, query = _query(_start("assistenza_start"))
    assert path == "/app/billing" and "estero" in query["err"]
    assert not state["posts"]


def test_private_customer_can_buy_a_service_with_the_tax_code(monkeypatch):
    state = _install(monkeypatch, switches={}, profile=IT_PRIVATE, role="studio")
    _start("assistenza_start")
    assert len(state["posts"]) == 1


@pytest.mark.parametrize("pack", [pack for pack, *_ in SERVICES])
def test_message_after_a_service_never_mentions_credits(pack):
    message = parse_qs(urlsplit(paypal_ui._receipt_url({"id": 1, "pack": pack})).query)["msg"][0]
    assert message.startswith("Pagamento completato") and "crediti" not in message


def test_message_after_a_credit_pack_is_unchanged():
    assert "crediti" in paypal_ui._receipt_url({"id": 1, "pack": "start"})


# --- Carta rifiutata e annullamento ----------------------------------------

def _return_with(monkeypatch, response, pack="link"):
    state = _install(monkeypatch, switches={})
    order = order_for(pack) if pack == "link" else {
        "id": 41, "user_id": 42, "pack": pack, "status": "pending", "amount_cents": 2900, "currency": "EUR",
        "payment_environment": "sandbox", "commercial_snapshot": None}
    state["order"] = {**order, "paypal_order_id": "PP-1", "created_at": 0}
    monkeypatch.setattr(paypal_ui.requests, "post", lambda *a, **k: response)
    result = paypal_ui.paypal_return(_request("/paypal/return"), token="PP-1", order_id=41)
    return state, *_query(result)


DECLINED = {"name": "UNPROCESSABLE_ENTITY", "details": [{"issue": "INSTRUMENT_DECLINED"}]}
NOT_APPROVED = {"name": "UNPROCESSABLE_ENTITY", "details": [{"issue": "ORDER_NOT_APPROVED"}]}


@pytest.mark.parametrize("payload", [DECLINED, NOT_APPROVED])
@pytest.mark.parametrize("pack,expected", [("link", "/app/piani"), ("generic_10", "/app/billing")])
def test_declined_card_says_that_nothing_was_charged(monkeypatch, pack, expected, payload):
    state, path, query = _return_with(monkeypatch, _ProviderResponse(422, payload), pack)
    assert path == expected and "rifiutato" in query["err"] and "non ti è stato addebitato nulla" in query["err"]
    changes = [sql for sql, _ in state["queries"] if sql.startswith("UPDATE orders")]
    # The order is closed, not reopened: the customer starts a new one, and this one is never captured again.
    assert "status='cancelled'" in changes[-1]
    assert not any("paypal_capture_requested_at=NULL" in sql for sql in changes)
    assert not any("status='paid'" in sql or "INSERT INTO" in sql for sql, _ in state["queries"])


@pytest.mark.parametrize("status,payload", [
    (500, DECLINED), (504, {}), (422, {"details": [{"issue": "ORDER_ALREADY_CAPTURED"}]}), (422, {}),
    (422, []), (422, {"details": None}), (422, {"details": [None]}),
])
def test_any_other_answer_stays_uncertain(monkeypatch, status, payload):
    state, path, query = _return_with(monkeypatch, _ProviderResponse(status, payload))
    assert path == "/app/billing" and query["err"].startswith("Stiamo verificando il pagamento.")
    assert not any("paypal_capture_requested_at=NULL" in sql or "status='cancelled'" in sql for sql, _ in state["queries"])


@pytest.mark.parametrize("pack,expected", [
    ("pass_link", ("/app/piani", "link")), ("pass_social1", ("/app/business-cards", None)), ("start", ("/app/billing", None)),
])
def test_cancelled_purchase_returns_where_it_started(monkeypatch, pack, expected):
    class Cursor:
        rowcount = 1

        def __enter__(self):
            return self

        def __exit__(self, *_):
            return False

        cursor = commit = lambda self, **_: self

        def execute(self, *_):
            return None

        def fetchone(self):
            return {"pack": pack}

    monkeypatch.setattr(paypal_ui, "require_any_role", lambda *_: {"id": 42, "role": "business"})
    monkeypatch.setattr(paypal_ui, "pg", Cursor)
    request = _request("/paypal/cancel")
    path, query = _query(paypal_ui.paypal_cancel(request, 77, paypal_ui._cancel_signature(request, 77)))
    assert (path, query.get("sku")) == expected
    assert query["msg"] == "Pagamento annullato. Non ti è stato addebitato nulla."


@pytest.mark.parametrize("pack,expected", [("pass_social1", "/app/business-cards"), ("start", "/app/billing"),
                                           ("pass_link", "/app/billing")])
def test_unreachable_paypal_brings_back_to_the_smartcard_page(monkeypatch, pack, expected):
    monkeypatch.setattr(paypal_ui, "_cancel_failed_order", lambda order_id: None)
    path, query = _query(paypal_ui._checkout_error(77, RuntimeError(), pack))
    assert path == expected and query["err"].startswith("PayPal non è temporaneamente raggiungibile.")
    path, query = _query(paypal_ui._capture_error(77, RuntimeError(), pack))
    assert path == expected and "Non pagare di nuovo" in query["err"]


def test_smartcard_message_promises_no_charge_only_when_nothing_was_asked():
    path, query = _query(paypal_ui._capture_error(77, RuntimeError(), "pass_social1", requested=False))
    assert path == "/app/business-cards" and "Non ti è stato addebitato nulla" in query["err"]


# --- Login dopo una sessione scaduta ---------------------------------------

def _app():
    app = FastAPI()

    @app.get("/app/pagina")
    @app.get("/app/voce/{number}")
    @app.get("/app/doppia")
    def page():
        return "ok"

    @app.post("/app/voce/{number}/salva")
    @app.post("/app/doppia")
    def save():
        return "ok"

    return app


def _login_next(method, path, referer="", query=""):
    headers = [(b"host", b"qr.example.test"), (b"cookie", b"session_token=old")]
    if referer:
        headers.append((b"referer", referer.encode()))
    request = Request({"type": "http", "method": method, "scheme": "https", "path": path, "query_string": query.encode(),
                       "root_path": "", "headers": headers, "server": ("qr.example.test", 443), "app": _app()})
    with pytest.raises(HTTPException) as redirect:
        auth_core._redirect_login(request)
    target, values = _query(redirect.value)
    assert target == "/login" and values["expired"] == "1"
    return values.get("next")


HOST = "https://qr.example.test"


@pytest.mark.parametrize("method,path,referer,expected", [
    ("GET", "/app/voce/3", "", "/app/voce/3"),
    ("GET", "/app/voce/3", f"{HOST}/app/pagina", "/app/voce/3"),
    ("POST", "/app/voce/3/salva", f"{HOST}/app/voce/3", "/app/voce/3"),
    ("POST", "/app/voce/3/salva", f"{HOST}/app/voce/3?tab=foto&msg=Salvato&err=No", "/app/voce/3?tab=foto"),
    ("POST", "/app/voce/3/salva", f"{HOST}/app/voce/3?next=%2Fapp%2Fpagina", "/app/voce/3?next=/app/pagina"),
    # No usable page: the login chooses the first page of the account.
    ("POST", "/app/voce/3/salva", "", None),
    ("POST", "/app/voce/3/salva", f"{HOST}/app/voce/3/salva", None),
    ("POST", "/app/voce/3/salva", f"{HOST}/inesistente", None),
    ("POST", "/app/voce/3/salva", "https://altro.example/app/pagina", None),
    ("POST", "/app/voce/3/salva", f"{HOST}//altro.example/app/pagina", None),
    ("POST", "/app/voce/3/salva", f"{HOST}@altro.example/app/pagina", None),
    # The same address also shows a page.
    ("POST", "/app/doppia", "", "/app/doppia"),
    ("DELETE", "/app/doppia", "https://altro.example/app/pagina", "/app/doppia"),
])
def test_login_returns_to_a_page_that_can_be_opened(method, path, referer, expected):
    assert _login_next(method, path, referer) == expected


def test_login_keeps_the_query_of_a_page():
    assert _login_next("GET", "/app/pagina", query="a=1&b=2") == "/app/pagina?a=1&b=2"


# --- Dati per la fattura ---------------------------------------------------

def test_wrong_invoice_data_come_back_without_passing_through_the_address(monkeypatch):
    from qrfacile_app.modules import billing_ui

    monkeypatch.setattr(billing_ui, "require_any_role", lambda *a, **k: {"id": 9, "email": "b@example.test", "role": "business"})
    monkeypatch.setattr(billing_ui, "require_csrf_or_same_origin", lambda request: None)
    monkeypatch.setattr(billing_ui, "load_billing_profile", lambda *a: {**COMPANY, "name": "Nome vecchio", "pec": "v@example.test"})
    typed = {**COMPANY, "customer_type": "association", "name": "Bar <Prove>", "fiscal_code": "123", "pec": ""}

    async def form():
        return {**typed, "next": "/app/piani?sku=link"}

    url = SimpleNamespace(scheme="https")
    sent = SimpleNamespace(form=form, headers={}, cookies={}, url=url)
    response = asyncio.run(billing_ui.billing_profile_post(sent))
    path, query = _query(response)
    assert response.status_code == 303 and path == "/app/billing-profile" and set(query) == {"err", "next"}
    cookie = response.headers["set-cookie"]
    assert "HttpOnly" in cookie and "Secure" in cookie and "Path=/app/billing-profile" in cookie
    name, value = cookie.split(";")[0].split("=", 1)

    class Database:
        def __enter__(self):
            return self

        def __exit__(self, *_):
            return False

        def cursor(self, **_):
            return self

    monkeypatch.setattr(billing_ui, "pg", Database)
    back = SimpleNamespace(headers={}, cookies={name: value.strip('"')}, url=url)
    page = billing_ui.billing_profile_get(back, err=query["err"], next=query["next"])
    html = page.body.decode()
    assert "Bar &lt;Prove&gt;" in html and "Nome vecchio" not in html and "v@example.test" not in html
    assert '<option value="association" selected>' in html and 'value="/app/piani?sku=link"' in html
    assert "Max-Age=0" in page.headers["set-cookie"] and page.headers["cache-control"] == "no-store"
    # Without the error the saved data are shown, and the copy is deleted anyway.
    plain = billing_ui.billing_profile_get(back)
    assert "Nome vecchio" in plain.body.decode() and "Max-Age=0" in plain.headers["set-cookie"]
