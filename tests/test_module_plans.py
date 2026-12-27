from datetime import datetime, timedelta, timezone

import pytest

from qrfacile_app.module_plans import CATALOG, MODULES, enabled, expiry, fits


def test_prices():
    assert {k: p.cents for k, p in CATALOG.items()} == {
        "link": 490,
        "vcard": 990,
        "quiz": 990,
        "menu": 4900,
        "events": 990,
        "marketing": 990,
        "warehouse": 9900,
        "business": 990,
        "professional": 2490,
        "ai": 490,
    }
    assert "wine" not in MODULES


@pytest.mark.parametrize("sku", list(CATALOG) + ["trial"])
def test_periods(sku):
    now = datetime(2028, 1, 31, 11, tzinfo=timezone.utc)
    end = expiry(sku, now)
    if sku == "trial":
        assert end - now == timedelta(days=90)
    elif sku in ("ai", "events"):
        assert end is None
    elif sku in ("business", "professional", "quiz", "marketing"):
        assert (end.year, end.month, end.day) == (2028, 2, 29)
    else:
        assert (end.year, end.month, end.day) == (2029, 1, 31)


@pytest.mark.parametrize("sku", list(CATALOG) + ["trial"])
def test_limits(sku):
    p = CATALOG["professional" if sku == "trial" else sku]
    zero = {"qr": 0, "ai": 0, "team": 0}
    assert not fits(sku, "wine", zero)
    assert not fits(sku, "ai", {**zero, "ai": p.ai})
    assert fits(sku, "ai", zero) == bool(p.ai)
    for k in MODULES:
        assert fits(sku, k, zero) == (
            sku in ("trial", "professional", "business") or sku == k
        )
        if sku != "quiz":
            assert not fits(sku, k, {**zero, "qr": p.qr})
    assert not fits(sku, "vcard", {**zero, "team": p.team})


def test_scope(monkeypatch):
    for k, v in {
        "QRFACILE_PRIVATE_ORIGIN": "https://qr-test.tailtest.ts.net",
        "APP_ENV": "staging",
        "QRFACILE_PLAN_PREVIEW": "1",
        "PAYPAL_MODE": "sandbox",
        "APP_BASE_URL": "https://qr-test.tailtest.ts.net",
    }.items():
        monkeypatch.setenv(k, v)
    assert enabled()
    monkeypatch.setenv("PAYPAL_MODE", "live")
    assert not enabled()
    monkeypatch.setenv("PAYPAL_MODE", "sandbox")
    monkeypatch.setenv("APP_ENV", "production")
    assert not enabled()
