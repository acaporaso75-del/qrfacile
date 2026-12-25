import pytest
from fastapi import HTTPException

from qrfacile_app import paypal_ui as pp
from qrfacile_app.checkout_ui import paypal_checkout_form
from tests.test_billing_paypal_checkout import _request
from tests.test_link_checkout_invoice import _install, _LinkCursor, US_COMPANY


@pytest.mark.parametrize("source", ["unknown", None, "sandbox", ""])
def test_live_rejects_unclassified_or_sandbox(monkeypatch, source):
    monkeypatch.setattr(pp, "PAYPAL_MODE", "live")
    with pytest.raises(HTTPException) as exc:
        pp._check_payment_environment({"payment_environment": source})
    assert exc.value.status_code == 409
    pp._check_payment_environment({"payment_environment": "live"})


@pytest.mark.parametrize("role", ["winery", "business", "studio", "admin"])
@pytest.mark.parametrize("enabled,accepted", [(False, True), (True, False), (True, True)])
def test_stop_before_provider(monkeypatch, role, enabled, accepted):
    state = _install(monkeypatch, switches={"link_sales_it": True, "link_sales_foreign": True},
                     profile=US_COMPANY, role=role)
    monkeypatch.setattr(pp, "PAYPAL_MODE", "live")
    monkeypatch.setattr(pp, "PAYPAL_WEBHOOK_ID", "fixture")
    old = _LinkCursor.fetchone

    def read(cur):
        if "FROM module_switches" in cur.last_sql:
            return {"n": 2 if enabled else 1}
        if "FROM legal_acceptances" in cur.last_sql:
            return {"n": 2 if accepted else 1}
        return old(cur)

    monkeypatch.setattr(_LinkCursor, "fetchone", read)
    req = _request("/paypal/start", "POST")
    req.scope["headers"][0] = (b"host", b"qrfacile.it")
    req.app.state.app_base_url = "https://www.qrfacile.it"
    with pytest.raises(HTTPException) as exc:
        pp.paypal_start(req, "generic_10", billing_winery_id=0, csrf_token=pp.csrf_token_for_request(req))
    assert exc.value.status_code == 403
    assert ("Italia" if enabled and accepted else "condizioni" if enabled else "attive") in exc.value.detail
    assert not state["posts"] and not any("INSERT INTO orders" in q for q, _ in state["queries"])


def test_business_callback_and_cancellation_keep_owner_checks(monkeypatch):
    state = _install(monkeypatch, switches={})

    def require(req, roles):
        assert "business" in roles
        return {"role": "business", "id": 42}

    monkeypatch.setattr(pp, "require_any_role", require)
    req = _request("/paypal/cancel")
    assert pp.paypal_cancel(req, 77, pp._cancel_signature(req, 77)).status_code == 303
    with pytest.raises(HTTPException) as exc:
        pp.paypal_return(_request("/paypal/return"), "PP-77", 77)
    assert exc.value.status_code == 404
    for sql, params in state["queries"]:
        assert "user_id=%s" in sql and params[:2] == (77, 42)


def test_order_disclosure(monkeypatch):
    monkeypatch.setenv("PAYPAL_MODE", "live")
    html = paypal_checkout_form(_request(), pack="generic_10")
    assert "Ordine con obbligo di pagare" in html and "10 crediti Link" in html
    assert "IVA inclusa" in html and "/app/link" in html


def test_gate_rejects_missing_webhook_and_unapproved_pack(monkeypatch):
    for hook, pack in [("", "start"), ("fixture", "assistenza_start")]:
        monkeypatch.setattr(pp, "PAYPAL_WEBHOOK_ID", hook)
        with pytest.raises(HTTPException) as exc:
            pp._live_checkout_gate(None, pack, 42)
        assert exc.value.status_code == 403


@pytest.mark.parametrize("kind,confirmation", [("private", "IT_ORDINARY"), ("company", ""), ("company", "IT_ORDINARY")])
def test_link_italy_pilot(monkeypatch, kind, confirmation):
    import json
    from tests.test_link_checkout_invoice import IT_PRIVATE
    from tests.test_billing_paypal_checkout import _ProviderResponse
    profile = dict(IT_PRIVATE, customer_type=kind)
    if kind == "company":
        profile.update(vat_number="12345678903", fiscal_code="12345678903", sdi="ABC1234")
    state = _install(monkeypatch, switches={"link_sales_it": True}, profile=profile)
    monkeypatch.setattr(pp, "PAYPAL_MODE", "live")
    monkeypatch.setattr(pp, "PAYPAL_WEBHOOK_ID", "fixture")
    old = _LinkCursor.fetchone

    def read(cur):
        if "FROM module_switches" in cur.last_sql or "FROM legal_acceptances" in cur.last_sql:
            return {"n": 2}
        return old(cur)

    def simulate(url, **kwargs):
        state["posts"].append(kwargs)
        return _ProviderResponse(payload={"id": "PP-77", "links": [
            {"rel": "approve", "href": "https://www.paypal.com/checkoutnow?token=TEST"}]})

    monkeypatch.setattr(pp, "_paypal_post", simulate)
    monkeypatch.setattr(_LinkCursor, "fetchone", read)
    req = _request("/paypal/start", "POST")
    req.scope["headers"][0] = (b"host", b"qrfacile.it")
    req.app.state.app_base_url = "https://www.qrfacile.it"

    def start():
        return pp.paypal_start(req, "generic_10", 0, pp.csrf_token_for_request(req), confirmation)

    if kind != "company" or not confirmation:
        with pytest.raises(HTTPException) as exc:
            start()
        assert exc.value.status_code == 422 and not state["posts"]
    else:
        assert start().headers["location"].startswith("https://www.paypal.com/")
        ctx = state["posts"][0]["json"]["application_context"]
        for key in ("return", "cancel"):
            assert ctx[key + "_url"].startswith("https://qrfacile.it/paypal/" + key + "?")
        frozen = json.loads(next(v[5] for sql, v in state["queries"] if sql.startswith("INSERT INTO orders")))
        assert frozen["category"] == "it" and frozen["gross_cents"] == 2900
        assert frozen["fiscal_confirmation"] == "IT_ORDINARY"
        assert frozen["legal_versions"] == pp.LINK_LEGAL_DOCUMENTS


@pytest.mark.parametrize("host", ["qrfacile.it", "WWW.QRFACILE.IT", "qrfacile.it:443"])
def test_callback_keeps_login_host(host):
    req = _request()
    req.scope["headers"] = [(b"host", host.encode()), (b"x-forwarded-host", b"example.invalid")]
    assert pp._live_return_origin(req, "https://www.qrfacile.it") == "https://" + host.lower().split(":")[0]


@pytest.mark.parametrize("hosts", [[], ["qrfacile.it", "www.qrfacile.it"], ["qrfacile.it:80"],
                                   ["example.invalid"], ["qrfacile.it.example.invalid"], ["localhost"]])
def test_callback_rejects_unexpected_host(hosts):
    req = _request()
    req.scope["headers"] = [(b"host", host.encode()) for host in hosts]
    with pytest.raises(HTTPException) as exc:
        pp._live_return_origin(req, "https://qrfacile.it")
    assert exc.value.status_code == 400
