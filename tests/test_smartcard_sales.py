from unittest.mock import Mock
import pytest
from fastapi import HTTPException
from qrfacile_app import paypal_ui as pp, pass_checkout as pc, smartcard_sales as sales
from qrfacile_app.services.vat import link_quote


@pytest.fixture
def live(monkeypatch):
    for k, v in dict(
        APP_ENV="production",
        APP_BASE_URL="https://qrfacile.it",
        PAYPAL_MODE="live",
        QRFACILE_SMARTCARD_TRIAL="1",
        QRFACILE_SMARTCARD_SALES="1",
        QRFACILE_PASS_CHECKOUT="0",
    ).items():
        monkeypatch.setenv(k, v)
    monkeypatch.setattr(pp, "PAYPAL_WEBHOOK_ID", "test")


@pytest.mark.parametrize(
    "sku,cents,seats",
    [("social1", 990, 1), ("social5", 3990, 5), ("social10", 6990, 10)],
)
def test_social_frozen_once(live, sku, cents, seats):
    q = link_quote(
        profile=dict(customer_type="company", country="IT"),
        gross_cents=cents,
        oss_threshold_exceeded=False,
        foreign_enabled=False,
    )
    snap = pc.freeze(sku, q, dict(customer_type="company", country="IT"))
    order = dict(
        pack="pass_" + sku,
        currency="EUR",
        qty=1,
        amount_cents=cents,
        payment_environment="live",
        id=2,
    )
    assert (
        pc.validate(order, snap) == sku
        and snap["team"] == seats
        and not snap["auto_renew"]
    )
    assert snap["wine_credits"] == snap["generic_credits"] == 0
    assert pp._receipt_url(order) == "/app/business-cards#smartcard"
    pp._live_checkout_gate(Mock(), order["pack"], 42)
    for field in (
        "team",
        "gross_cents",
        "auto_renew",
        "wine_credits",
        "generic_credits",
    ):
        with pytest.raises(HTTPException):
            pc.validate(order, dict(snap, **{field: 99}))


@pytest.mark.parametrize(
    "field",
    [
        "APP_BASE_URL",
        "APP_ENV",
        "PAYPAL_MODE",
        "QRFACILE_SMARTCARD_TRIAL",
        "QRFACILE_SMARTCARD_SALES",
    ],
)
def test_social_isolation(live, field, monkeypatch):
    assert not sales.enabled("sandbox")
    with pytest.raises(HTTPException):
        pp._live_checkout_gate(Mock(), "pass_marketing", 1)
    monkeypatch.delenv(field)
    with pytest.raises(HTTPException):
        pp._live_checkout_gate(Mock(), "pass_social1", 1)


@pytest.mark.parametrize(
    "expired,active,count,pending,ok",
    [
        (False, False, 1, False, False),
        (True, True, 1, False, False),
        (True, False, 2, False, False),
        (True, False, 1, True, False),
        (True, False, 1, False, True),
    ],
)
def test_social_start(live, expired, active, count, pending, ok):
    cur = Mock()
    cur.fetchone.side_effect = [
        dict(name="qrfacile_db"),
        expired,
        active,
        dict(n=count),
        pending,
    ]
    if ok:
        sales.check_start(cur, 1, "social1", "live")
    else:
        with pytest.raises(HTTPException):
            sales.check_start(cur, 1, "social1", "live")


@pytest.mark.parametrize(
    "sku,total", [("social1", "9.90"), ("social5", "39.90"), ("social10", "69.90")]
)
def test_smartcard_danea_is_distinct_from_credits(sku, total):
    from xml.etree import ElementTree as ET
    from qrfacile_app.services.invoice_handoff import build_easyfatt_xml, invoice_data

    plan = sales.PLANS[sku]
    customer = dict(name="Prova", customer_type="company", country="IT")
    quote = link_quote(
        profile=customer,
        gross_cents=plan.cents,
        oss_threshold_exceeded=False,
        foreign_enabled=False,
    )
    snap = pc.freeze(sku, quote, customer)
    order = dict(
        id=19,
        status="paid",
        payment_environment="sandbox",
        paid_at=1800000000,
        amount_cents=plan.cents,
        commercial_snapshot=snap,
    )
    doc = ET.fromstring(build_easyfatt_xml(invoice_data(order))).find(
        "./Documents/Document"
    )
    assert doc.findtext("Rows/Row/Code") == "QRFACILE-SC-" + str(plan.team)
    assert plan.name in doc.findtext("Rows/Row/Description")
    assert doc.findtext("Total") == total


@pytest.mark.integration
@pytest.mark.parametrize("refused", [True, False])
def test_only_a_refused_smartcard_payment_can_be_repeated_at_once(local_test_database_url, monkeypatch, refused):
    import json
    from uuid import uuid4

    import psycopg
    from psycopg import sql
    from psycopg.rows import dict_row
    from psycopg.types.json import Jsonb
    from tests.test_billing_paypal_checkout import _ProviderResponse, _request

    schema = "smartcard_test_" + uuid4().hex

    def connect():
        return psycopg.connect(local_test_database_url, options=f"-csearch_path={schema}", connect_timeout=5)

    customer = dict(customer_type="company", country="IT")
    quote = link_quote(profile=customer, gross_cents=990, oss_threshold_exceeded=False, foreign_enabled=False)
    calls = []

    def capture(*args, **kwargs):
        calls.append("capture")
        if refused:
            return _ProviderResponse(422, {"details": [{"issue": "INSTRUMENT_DECLINED"}]})
        return _ProviderResponse(504)

    def lookup(*args, **kwargs):
        calls.append("lookup")
        return _ProviderResponse(200, {"id": "PP-7", "status": "APPROVED"})

    def new_purchase():
        with connect() as conn, conn.cursor(row_factory=dict_row) as cur:
            sales.check_start(cur, 42, "social1", "sandbox")

    monkeypatch.setattr(sales, "enabled", lambda mode: True)
    monkeypatch.setattr(sales, "lock", lambda *a: None)  # the test database has another name
    monkeypatch.setattr(pp, "PAYPAL_MODE", "sandbox")
    monkeypatch.setenv("PAYPAL_MODE", "sandbox")
    monkeypatch.setattr(pp, "pg", connect)
    monkeypatch.setattr(pp, "require_any_role", lambda *a: {"id": 42, "role": "business"})
    monkeypatch.setattr(pp, "_paypal_token", lambda: "sandbox-test")
    monkeypatch.setattr(pp, "_paypal_post", capture)
    monkeypatch.setattr(pp.requests, "get", lookup)
    monkeypatch.setattr(pp, "_verify_paypal_webhook", lambda *a: True)
    with psycopg.connect(local_test_database_url, autocommit=True) as owner:
        owner.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
        try:
            with connect() as conn:
                conn.execute("""CREATE TABLE orders(id bigint PRIMARY KEY,user_id bigint,status text,qty int DEFAULT 1,
                    paypal_order_id text,pack text,commercial_snapshot jsonb,amount_cents int,currency text,
                    payment_environment text,paid_at bigint,created_at bigint,paypal_capture_id text,
                    paypal_capture_requested_at timestamptz);
                    CREATE TABLE smartcard_trials(owner_id bigint,expires_at timestamptz);
                    INSERT INTO smartcard_trials VALUES (42,now()-interval '1 day');
                    CREATE TABLE smartcard_sales(order_id bigint,owner_id bigint,environment text,seats int,
                    starts_at timestamptz,ends_at timestamptz);
                    CREATE TABLE business_cards(owner_user_id bigint,published jsonb,suspended_at timestamptz);
                    CREATE TABLE paypal_webhook_events(id bigserial,event_id text UNIQUE,event_type text,
                    payment_environment text,verification_status text,resource_id text,paypal_order_id text,
                    payload_sha256 text,verified_at timestamptz,order_id bigint,paypal_capture_id text,
                    failure_code text,processed_at timestamptz);
                    CREATE TABLE audit_log(user_id bigint,role text,action text,entity_type text,entity_id bigint,
                    ip text,user_agent text,meta jsonb,created_at timestamptz)""")
                conn.execute("""INSERT INTO orders(id,user_id,status,paypal_order_id,pack,commercial_snapshot,
                    amount_cents,currency,payment_environment,created_at)
                    VALUES(7,42,'pending','PP-7','pass_social1',%s,990,'EUR','sandbox',extract(epoch FROM now())::bigint)""",
                    (Jsonb(pc.freeze("social1", quote, customer)),))
            with pytest.raises(HTTPException) as busy:
                new_purchase()
            assert busy.value.status_code == 409
            # The customer comes back from PayPal and then reopens the same page.
            for _ in range(2):
                location = pp.paypal_return(_request("/paypal/return"), "PP-7", 7).headers["location"]
                assert ("rifiutato" in location) is refused and ("Stiamo+verificando" in location) is not refused
            with connect() as conn:
                state = conn.execute("SELECT status,paid_at,paypal_capture_requested_at IS NOT NULL FROM orders").fetchone()
            if refused:
                assert calls == ["capture"] and state == ("cancelled", None, True)
                new_purchase()
            else:
                assert calls == ["capture", "lookup"] and state == ("pending", None, True)
                with pytest.raises(HTTPException) as busy:
                    new_purchase()
                assert busy.value.status_code == 409
            # PayPal repeats its notices: a refusal is only filed, and never twice.
            event = {"id": "WH-7", "event_type": "PAYMENT.CAPTURE.DENIED", "resource": {
                "id": "CAP-7", "status": "DECLINED", "supplementary_data": {"related_ids": {"order_id": "PP-7"}}}}
            answers = [json.loads(pp._process_webhook(b"{}", event, "WH-7", event["event_type"], {}).body)["status"]
                       for _ in range(2)]
            assert answers == ["manual_review", "duplicate"]
            with connect() as conn:
                assert conn.execute("SELECT status FROM orders").fetchone() == state[:1]
                assert conn.execute("SELECT count(*) FROM smartcard_sales").fetchone() == (0,)
                assert conn.execute("SELECT count(*) FROM paypal_webhook_events").fetchone() == (1,)
                assert conn.execute("SELECT count(*) FROM audit_log").fetchone() == (1,)
        finally:
            owner.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))


def test_every_purchase_form_blocks_the_second_click(live, monkeypatch):
    from qrfacile_app import business_card_ui
    from qrfacile_app.checkout_ui import paypal_checkout_script

    monkeypatch.setattr(sales, "access", lambda uid: (None, 1))
    monkeypatch.setattr(sales, "waiting", lambda uid: None)
    monkeypatch.setattr(business_card_ui, "form_token", lambda request: "")
    html = sales.panel(None, 1)
    forms = html.split("<form ")[1:]
    assert len(forms) == len(sales.PLANS)
    for form in forms:
        assert "data-paypal-checkout" in form.split(">", 1)[0]
        assert "<button data-paypal-submit>" in form and "data-paypal-status" in form
    assert html.count(paypal_checkout_script()) == 1
    # Nothing to buy online above the largest plan: no form and no script.
    monkeypatch.setattr(sales, "access", lambda uid: (None, 11))
    assert "<form" not in sales.panel(None, 1) and "<script" not in sales.panel(None, 1)
