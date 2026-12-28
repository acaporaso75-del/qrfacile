"""Ricezione degli avvisi PayPal, uso del token e messaggi dopo il pagamento. Tutto simulato."""
from __future__ import annotations

import asyncio
import hashlib
import json
import threading
from unittest.mock import MagicMock
from urllib.parse import parse_qs, urlsplit

import pytest
from fastapi import FastAPI

from qrfacile_app import paypal_ui
from qrfacile_app.csrf_core import csrf_token_for_request
from tests.test_billing_paypal_checkout import _install_checkout_mocks, _ProviderResponse, _request

LIMIT = 262_144
HEADERS = [
    (b"paypal-transmission-id", b"T-1"),
    (b"paypal-transmission-time", b"2026-10-29T12:00:00Z"),
    (b"paypal-cert-url", b"https://api.sandbox.paypal.com/v1/notifications/certs/CERT-1"),
    (b"paypal-auth-algo", b"SHA256withRSA"),
    (b"paypal-transmission-sig", b"signature-value"),
]


@pytest.fixture(autouse=True)
def _simulated_paypal(monkeypatch):
    monkeypatch.setattr(paypal_ui, "PAYPAL_MODE", "sandbox")
    monkeypatch.setattr(paypal_ui, "PAYPAL_BASE", "https://api-m.sandbox.paypal.com")
    monkeypatch.setattr(paypal_ui, "PAYPAL_WEBHOOK_ID", "WH-TEST")
    monkeypatch.setattr(paypal_ui, "PAYPAL_CLIENT_ID", "client-test")
    monkeypatch.setattr(paypal_ui, "PAYPAL_SECRET", "test-only")  # pragma: allowlist secret
    monkeypatch.setattr(paypal_ui, "_token_cache", None, raising=False)
    monkeypatch.setattr(paypal_ui.requests, "post", lambda *a, **k: pytest.fail("Chiamata reale a PayPal"))
    monkeypatch.setattr(paypal_ui.requests, "get", lambda *a, **k: pytest.fail("Chiamata reale a PayPal"))


def _app():
    app = FastAPI()
    app.include_router(paypal_ui.router)

    @app.get("/leggera")
    def leggera():
        return {"ok": True}

    return app


async def _call(app, method, path, chunks=(b"",), headers=()):
    """Send one ASGI request; return status, body and how many chunks were read."""
    chunks = list(chunks)
    sent, read = [], 0

    async def receive():
        nonlocal read
        if read >= len(chunks):
            await asyncio.Event().wait()
        read += 1
        return {"type": "http.request", "body": chunks[read - 1], "more_body": read < len(chunks)}

    async def send(message):
        sent.append(message)

    await app({
        "type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": method,
        "scheme": "http", "path": path, "raw_path": path.encode(), "query_string": b"",
        "root_path": "", "headers": list(headers), "client": ("127.0.0.1", 1), "server": ("test", 80),
    }, receive, send)
    body = b"".join(m.get("body", b"") for m in sent if m["type"] == "http.response.body")
    return sent[0]["status"], body, read


def _event(padding=0):
    event = {"id": "WH-1", "event_type": "TEST.EVENT", "resource": {"id": "R-1"}, "pad": ""}
    if padding:
        event["pad"] = "x" * (padding - len(json.dumps(event)))
    return json.dumps(event).encode()


def _database(monkeypatch):
    threads = []
    conn = MagicMock()
    conn.__enter__.return_value = conn
    cur = conn.cursor.return_value.__enter__.return_value
    cur.fetchone.return_value = {"id": 1}

    def pg():
        threads.append(threading.current_thread())
        return conn

    monkeypatch.setattr(paypal_ui, "pg", pg)
    return cur, threads


# --- Corpo della richiesta -------------------------------------------------

def test_body_over_the_limit_stops_the_reading(monkeypatch):
    monkeypatch.setattr(paypal_ui, "_verify_paypal_webhook", lambda *a: pytest.fail("Corpo troppo grande elaborato"))
    chunks = [b"x" * 65_536] * 50
    status, _, read = asyncio.run(_call(_app(), "POST", "/paypal/webhook", chunks, HEADERS))
    assert status == 413
    assert read == 5  # the first four parts are exactly the limit


def test_declared_length_over_the_limit_is_refused_without_reading(monkeypatch):
    monkeypatch.setattr(paypal_ui, "_verify_paypal_webhook", lambda *a: pytest.fail("Corpo troppo grande elaborato"))
    headers = HEADERS + [(b"content-length", str(LIMIT + 1).encode())]
    status, _, read = asyncio.run(_call(_app(), "POST", "/paypal/webhook", [b"x" * 1024] * 300, headers))
    assert (status, read) == (413, 0)


def test_empty_body_is_still_refused():
    assert asyncio.run(_call(_app(), "POST", "/paypal/webhook"))[0] == 413


def test_body_of_exactly_the_limit_arrives_whole(monkeypatch):
    raw = _event(LIMIT)
    assert len(raw) == LIMIT
    verified = []
    monkeypatch.setattr(paypal_ui, "_verify_paypal_webhook", lambda event, headers: verified.append(event) or True)
    cur, _ = _database(monkeypatch)
    chunks = [raw[i:i + 10_000] for i in range(0, LIMIT, 10_000)]
    headers = HEADERS + [(b"content-length", str(LIMIT).encode())]
    status, body, _ = asyncio.run(_call(_app(), "POST", "/paypal/webhook", chunks, headers))
    assert status == 200 and json.loads(body) == {"ok": True, "status": "ignored"}
    assert verified == [json.loads(raw)]
    assert cur.execute.call_args_list[0].args[1][-1] == hashlib.sha256(raw).hexdigest()


# --- Lavoro lento ----------------------------------------------------------

def test_other_pages_answer_while_many_notifications_are_being_verified(monkeypatch):
    release = threading.Event()
    started = threading.Event()

    def slow_verification(event, headers):
        started.set()
        release.wait(10)
        return False

    monkeypatch.setattr(paypal_ui, "_verify_paypal_webhook", slow_verification)
    app = _app()

    async def scenario():
        # More than the 40 threads shared by all the ordinary pages.
        notifications = [
            asyncio.create_task(_call(app, "POST", "/paypal/webhook", [_event()], HEADERS)) for _ in range(45)
        ]
        try:
            while not started.is_set():
                await asyncio.sleep(0.01)
            page = await asyncio.wait_for(_call(app, "GET", "/leggera"), 2)
            in_progress = not any(task.done() for task in notifications)
        finally:
            release.set()
        return page[0], in_progress, [result[0] for result in await asyncio.gather(*notifications)]

    # Ends the test even if the verifications hold up everything else.
    safety = threading.Timer(4, release.set)
    safety.start()
    try:
        page, in_progress, results = asyncio.run(scenario())
    finally:
        safety.cancel()
    assert page == 200
    assert in_progress, "La pagina ha risposto solo dopo le verifiche"
    assert results == [400] * 45


def test_verification_and_database_work_run_outside_the_event_loop(monkeypatch):
    verified_in = []
    monkeypatch.setattr(
        paypal_ui, "_verify_paypal_webhook",
        lambda *a: verified_in.append(threading.current_thread()) or True,
    )
    _, database_in = _database(monkeypatch)
    assert asyncio.run(_call(_app(), "POST", "/paypal/webhook", [_event()], HEADERS))[0] == 200
    assert verified_in and database_in
    assert threading.main_thread() not in verified_in + database_in


# --- Token -----------------------------------------------------------------

class _Provider:
    """Simulated PayPal: numbered tokens; `refused` tokens get a 401."""

    def __init__(self, monkeypatch, expires_in=32_400, answer=None):
        self.expires_in, self.answer = expires_in, answer or {"verification_status": "SUCCESS"}
        self.tokens, self.calls, self.refused = 0, [], set()
        monkeypatch.setattr(paypal_ui, "_paypal_post", self.post)
        monkeypatch.setattr(paypal_ui.requests, "get", self.post)

    def post(self, url, **kwargs):
        if url.endswith("/oauth2/token"):
            self.tokens += 1
            payload = {"access_token": f"token-{self.tokens}"}
            if self.expires_in is not None:
                payload["expires_in"] = self.expires_in
            return _ProviderResponse(200, payload)
        self.calls.append((url, kwargs))
        if kwargs["headers"]["Authorization"].removeprefix("Bearer ") in self.refused:
            return _ProviderResponse(401)
        return _ProviderResponse(200, self.answer)

    def used(self):
        return [kwargs["headers"]["Authorization"] for _, kwargs in self.calls]


def _clock(monkeypatch):
    clock = {"now": 1000.0}
    monkeypatch.setattr(paypal_ui, "_monotonic", lambda: clock["now"], raising=False)
    return clock


def test_token_is_reused_until_shortly_before_it_expires(monkeypatch):
    clock, provider = _clock(monkeypatch), _Provider(monkeypatch, expires_in=3600)
    assert [paypal_ui._paypal_token() for _ in range(3)] == ["token-1"] * 3
    clock["now"] += 3000
    assert paypal_ui._paypal_token() == "token-1"
    clock["now"] += 590  # still valid for ten seconds: too few for a slow call
    assert paypal_ui._paypal_token() == "token-2"
    assert provider.tokens == 2


@pytest.mark.parametrize("expires_in", [None, 0, -5, "abc", True, 30])
def test_token_without_a_usable_expiry_is_not_kept(monkeypatch, expires_in):
    _clock(monkeypatch)
    _Provider(monkeypatch, expires_in=expires_in)
    assert [paypal_ui._paypal_token(), paypal_ui._paypal_token()] == ["token-1", "token-2"]


def test_token_is_not_shared_between_environments(monkeypatch):
    _clock(monkeypatch)
    _Provider(monkeypatch)
    assert paypal_ui._paypal_token() == "token-1"
    monkeypatch.setattr(paypal_ui, "PAYPAL_BASE", "https://api-m.paypal.com")
    assert paypal_ui._paypal_token() == "token-2"


def _headers():
    return {name.decode(): value.decode() for name, value in HEADERS}


def test_refused_token_is_renewed_once_for_the_verification(monkeypatch):
    provider = _Provider(monkeypatch)
    paypal_ui._paypal_token()
    provider.refused = {"token-1"}
    assert paypal_ui._verify_paypal_webhook({"id": "WH-1"}, _headers()) is True
    assert provider.used() == ["Bearer token-1", "Bearer token-2"]
    assert paypal_ui._verify_paypal_webhook({"id": "WH-2"}, _headers()) is True
    assert provider.tokens == 2


def test_verification_stops_after_one_renewal(monkeypatch):
    provider = _Provider(monkeypatch)
    provider.refused = {f"token-{n}" for n in range(1, 10)}
    with pytest.raises(paypal_ui.HTTPException) as refused:
        paypal_ui._verify_paypal_webhook({"id": "WH-1"}, _headers())
    assert refused.value.status_code == 503
    assert len(provider.calls) == 2


def _pending_order(state, **changes):
    from qrfacile_app.annual_packages import annual_quote

    state["order"] = {
        "id": 77, "user_id": 42, "pack": "annual_start", "status": "pending", "amount_cents": 12078,
        "currency": "EUR", "paypal_order_id": "PP-77", "payment_environment": "sandbox",
        "commercial_snapshot": annual_quote("annual_start", "IT", "12345678903"), **changes,
    }


CAPTURED = {"id": "PP-77", "status": "COMPLETED", "purchase_units": [{"payments": {"captures": [
    {"id": "CAP-1", "status": "COMPLETED", "amount": {"currency_code": "EUR", "value": "120.78"}}]}}]}


@pytest.mark.parametrize("already_requested", [False, True])
def test_refused_token_does_not_leave_a_payment_unconfirmed(monkeypatch, already_requested):
    real_token = paypal_ui._paypal_token
    state = _install_checkout_mocks(monkeypatch, None)
    monkeypatch.setattr(paypal_ui, "_paypal_token", real_token)
    provider = _Provider(monkeypatch, answer=CAPTURED)
    _pending_order(state, paypal_capture_requested_at=1 if already_requested else None)
    paypal_ui._paypal_token()
    provider.refused = {"token-1"}
    response = paypal_ui.paypal_return(_request("/paypal/return"), token="PP-77", order_id=77)
    assert "msg=" in response.headers["location"]
    assert provider.used() == ["Bearer token-1", "Bearer token-2"]
    (first_url, first), (second_url, second) = provider.calls
    assert first_url == second_url and first_url.endswith("/capture") is not already_requested
    # The repeated request keeps the same identifier: PayPal cannot charge twice.
    expected = None if already_requested else "qrfacile-capture-77"
    assert first["headers"].get("PayPal-Request-Id") == second["headers"].get("PayPal-Request-Id") == expected
    assert sum("INSERT INTO credit_ledger" in sql for sql, _ in state["queries"]) == 1


def test_capture_refused_without_a_new_token_can_be_tried_again(monkeypatch):
    real_token = paypal_ui._paypal_token
    state = _install_checkout_mocks(monkeypatch, None)
    monkeypatch.setattr(paypal_ui, "_paypal_token", real_token)
    provider = _Provider(monkeypatch, answer=CAPTURED)
    _pending_order(state)
    paypal_ui._paypal_token()
    provider.refused = {"token-1"}

    def unreachable(url, **kwargs):
        if url.endswith("/oauth2/token"):
            raise paypal_ui.requests.ConnectionError("simulated")
        return provider.post(url, **kwargs)

    monkeypatch.setattr(paypal_ui, "_paypal_post", unreachable)
    response = paypal_ui.paypal_return(_request("/paypal/return"), token="PP-77", order_id=77)
    assert "err=" in response.headers["location"]
    assert len(provider.calls) == 1
    reservations = [sql for sql, _ in state["queries"] if "SET paypal_capture_requested_at" in sql]
    assert ["=now()" in sql for sql in reservations] == [True, False]
    assert not any("INSERT INTO credit_ledger" in sql for sql, _ in state["queries"])


def test_refused_token_is_renewed_when_an_order_is_created(monkeypatch):
    real_token = paypal_ui._paypal_token
    _install_checkout_mocks(monkeypatch, None)
    monkeypatch.setattr(paypal_ui, "_paypal_token", real_token)
    approve = "https://www.sandbox.paypal.com/checkoutnow?token=TEST"
    provider = _Provider(monkeypatch, answer={"id": "PP-77", "links": [{"rel": "approve", "href": approve}]})
    paypal_ui._paypal_token()
    provider.refused = {"token-1"}
    request = _request("/paypal/start", "POST")
    response = paypal_ui.paypal_start(request, "generic_10", csrf_token=csrf_token_for_request(request))
    assert response.headers["location"] == approve
    assert [kwargs["headers"]["PayPal-Request-Id"] for _, kwargs in provider.calls] == ["qrfacile-order-77"] * 2
    assert provider.calls[0][1]["json"] == provider.calls[1][1]["json"]


# --- Messaggi --------------------------------------------------------------

def _message(response, key):
    return parse_qs(urlsplit(response.headers["location"]).query).get(key, [""])[0]


@pytest.mark.parametrize("cancelled,expected", [
    (1, "Pagamento annullato. Non ti è stato addebitato nulla."),
    (0, ""),  # already paid, being captured or not theirs: nothing to promise
])
def test_cancellation_message_appears_only_when_the_order_was_cancelled(monkeypatch, cancelled, expected):
    monkeypatch.setattr(paypal_ui, "require_any_role", lambda *a: {"id": 42, "role": "winery"})
    cur, _ = _database(monkeypatch)
    cur.rowcount = cancelled
    request = _request("/paypal/cancel")
    response = paypal_ui.paypal_cancel(request, 77, paypal_ui._cancel_signature(request, 77))
    assert response.status_code == 303
    assert urlsplit(response.headers["location"]).path == "/app/billing"
    assert _message(response, "msg") == expected


def test_uncertain_payment_message_says_not_to_pay_again():
    text = _message(paypal_ui._capture_error(77, RuntimeError()), "err")
    assert text == (
        "Stiamo verificando il pagamento. Non pagare di nuovo: controlla questa pagina "
        "tra qualche minuto o scrivi all'assistenza."
    )
