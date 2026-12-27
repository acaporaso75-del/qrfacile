from datetime import datetime, timezone
from unittest.mock import Mock
import pytest
from fastapi import HTTPException
from qrfacile_app import pass_checkout as pc, paypal_ui
from qrfacile_app.services.vat import link_quote


def order_for(sku):
    customer = dict(country="IT", customer_type="company")
    amount = pc.CATALOG[sku].cents
    quote = link_quote(
        profile=customer,
        gross_cents=amount,
        oss_threshold_exceeded=False,
        foreign_enabled=False,
    )
    snap = pc.freeze(sku, quote, customer)
    return dict(
        pack="pass_" + sku,
        id=41,
        user_id=5,
        qty=1,
        currency="EUR",
        status="pending",
        payment_environment="sandbox",
        amount_cents=amount,
        commercial_snapshot=snap,
    )


@pytest.fixture
def sandbox(monkeypatch):
    for k, v in dict(
        QRFACILE_PRIVATE_ORIGIN="https://qr-test.tailtest.ts.net",
        APP_ENV="staging",
        PAYPAL_MODE="sandbox",
        QRFACILE_PASS_CHECKOUT="1",
        APP_BASE_URL="https://qr-test.tailtest.ts.net",
        QRFACILE_PLAN_PREVIEW="1",
    ).items():
        monkeypatch.setenv(k, v)


@pytest.mark.parametrize("sku", pc.CATALOG)
def test_one_pass_no_credits_or_renewal(sku, sandbox):
    o = order_for(sku)
    cur = Mock(rowcount=1)
    cur.fetchone.return_value = dict(
        name="qrfacile_staging_db", ts=datetime.now(timezone.utc)
    )
    assert paypal_ui._fulfill_completed_order(cur, o, "CAP", 1800000000)
    o.update(status="paid", paypal_capture_id="CAP")
    assert not paypal_ui._fulfill_completed_order(cur, o, "CAP", 1800000001)
    queries = [c.args[0] for c in cur.execute.call_args_list]
    assert sum("INSERT INTO module_passes" in q for q in queries) == 1
    assert not any("credit" in q or "subscription" in q for q in queries)
    assert cur.execute.call_args.args[1][:5] == (
        5,
        sku,
        "paypal_sandbox",
        "order:41",
        pc.CATALOG[sku].cents,
    )


@pytest.mark.parametrize(
    "key,value",
    [
        ("wine_credits", 1),
        ("generic_credits", 2),
        ("gross_cents", 1),
        ("auto_renew", True),
        ("currency", "USD"),
        ("months", 99),
        ("sku", "professional"),
    ],
)
def test_bad_terms(key, value):
    o = order_for("link")
    with pytest.raises(HTTPException):
        pc.validate(o, {**o["commercial_snapshot"], key: value})


def test_mode_switches(monkeypatch, sandbox):
    assert pc.checkout_enabled("sandbox") and not pc.checkout_enabled("live")
    monkeypatch.setenv("PAYPAL_MODE", "live")
    assert not pc.checkout_enabled("live")
    monkeypatch.setenv("APP_BASE_URL", "https://qrfacile.it")
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("QRFACILE_PLANS", "1")
    assert pc.checkout_enabled("live") and not pc.checkout_enabled("sandbox")
    monkeypatch.delenv("QRFACILE_PASS_CHECKOUT")
    assert not pc.checkout_enabled("live")
    from qrfacile_app.module_plans import grant

    with pytest.raises(HTTPException):
        grant(None, 1, "professional", "a" * 32)


def test_resubmission():
    cur = Mock()
    cur.fetchone.side_effect = [(5,), None]
    pc.reserve(cur, 5, "e" * 32)
    with pytest.raises(HTTPException):
        pc.reserve(cur, 5, "e" * 32)


def test_sandbox_checkout_cannot_grant_simulation(sandbox):
    from qrfacile_app.module_plans import grant

    with pytest.raises(HTTPException):
        grant(None, 5, "professional", "a" * 32)


@pytest.mark.parametrize("duplicate", [False, True])
def test_pass_receipt_preserves_credit_checkout(duplicate):
    assert (
        paypal_ui._receipt_url(order_for("ai"), duplicate=duplicate)
        == "/app/piani?ordine=41#ricevuta"
    )
    assert paypal_ui._receipt_url({"pack": "start"}, duplicate=duplicate).startswith(
        "/app/billing?"
    )
