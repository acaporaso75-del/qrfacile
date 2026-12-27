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
