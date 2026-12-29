"""Pagine di acquisto e pagamento seguono le stesse regole: chi non può comprare legge il motivo e non trova «Paga»."""
from __future__ import annotations

import re
from html import unescape

import pytest
from fastapi import HTTPException

from qrfacile_app import billing_ui, checkout_ui, module_plan_ui, paypal_ui, pricing_ui
from qrfacile_app.modules import switches
from tests.test_billing_paypal_checkout import _request
from tests.test_g5_link_spento import COMPANY, OPEN, Cursor, link  # noqa: F401 - fixture condivisa
from tests.test_link_checkout_invoice import _install

ROLES = ("winery", "studio", "collaborator", "business", "admin")
NOT_YET = "QR Link 10 non è ancora in vendita"
ADMIN = "account amministratore"


def words(html):
    return " ".join(unescape(re.sub(r"<[^>]+>", " ", html)).split())


# ---------------------------------------------------------------- prezzi pubblici


@pytest.mark.parametrize("sales", [True, False])
def test_public_prices_say_when_the_link_pack_is_not_on_sale(link, sales):  # noqa: F811
    link(True, sales)
    html = pricing_ui._link_pricing_section()
    text = words(html)
    assert (NOT_YET in text) is not sales
    assert "QR Link 10: € 29 IVA inclusa" in text and "I primi 3 QR sono gratuiti" in text
    assert 'href="/register-business"' in html


def test_public_prices_without_link_stay_silent(link):  # noqa: F811
    link(False, False)
    assert pricing_ui._link_pricing_section() == ""


# ---------------------------------------------------------------- amministratore


@pytest.fixture
def live(monkeypatch, link):  # noqa: F811
    link(True)
    monkeypatch.setenv("PAYPAL_MODE", "live")
    monkeypatch.setattr(paypal_ui, "PAYPAL_WEBHOOK_ID", "prova")
    monkeypatch.setattr(paypal_ui.pass_checkout, "checkout_enabled", lambda mode: True)


def reasons(cur, role):
    return billing_ui._link_refusal(cur, 5, role), module_plan_ui.refusal(cur, 5, "link", role)


def test_admin_is_not_sent_to_conditions_it_never_sees(live):
    not_accepted = Cursor(**{**OPEN, "legal_acceptances": {"n": 0}})
    for reason in reasons(not_accepted, "admin"):
        assert ADMIN in reason and "/app/link" not in reason
    for role in ("winery", "studio", "business"):
        for reason in reasons(not_accepted, role):
            assert 'href="/app/link"' in reason and ADMIN not in reason


def test_admin_reads_the_general_reason_first(live, link):  # noqa: F811
    link(True, sales=False)
    for reason in reasons(Cursor(**{**OPEN, "module_switches": {"n": 1}}), "admin"):
        assert "Vendite Link non attive" in reason and "/app/link" not in reason
    link(True)
    assert reasons(Cursor(**OPEN), "admin") == ("", "")


# ---------------------------------------------------------------- una sola regola per le aziende


@pytest.mark.parametrize("sales", [True, False])
@pytest.mark.parametrize("pack", ["generic_10", "start", "assistenza_start"])
@pytest.mark.parametrize("role", ROLES)
def test_sandbox_page_and_payment_refuse_the_same_companies(monkeypatch, role, pack, sales):
    """Il comportamento di sempre: vale prima e dopo aver scritto la regola una volta sola."""
    refused = role == "business" and (pack != "generic_10" or not sales)
    monkeypatch.setattr(switches, "is_enabled", lambda key: sales)
    state = _install(monkeypatch, switches={"link_sales_it": sales}, profile=COMPANY, role=role)
    request = _request("/paypal/start", "POST")
    fields = dict(billing_winery_id=0, csrf_token=paypal_ui.csrf_token_for_request(request), fiscal_confirmation="IT_ORDINARY")
    if refused:
        with pytest.raises(HTTPException) as error:
            paypal_ui.paypal_start(request, pack, **fields)
        assert (error.value.status_code, error.value.detail) == (403, "Acquisto non ancora disponibile per questo account")
        assert state["queries"] == [] and state["posts"] == []
    else:
        assert paypal_ui.paypal_start(request, pack, **fields).status_code == 303
    if pack == "generic_10":
        monkeypatch.setenv("PAYPAL_MODE", "sandbox")
        assert billing_ui._link_refusal(None, 5, role) == ("Vendite Link non attive." if refused else "")


def test_the_rule_is_really_the_shared_one(monkeypatch):
    """Cambiata la regola comune, cambiano insieme la pagina e il pagamento."""
    assert billing_ui.business_refused is paypal_ui.business_refused is checkout_ui.business_refused
    for module in (billing_ui, paypal_ui):
        monkeypatch.setattr(module, "business_refused", lambda role, pack, is_enabled: True)
    monkeypatch.setenv("PAYPAL_MODE", "sandbox")
    _install(monkeypatch, switches={"link_sales_it": True}, profile=COMPANY, role="winery")
    request = _request("/paypal/start", "POST")
    with pytest.raises(HTTPException) as error:
        paypal_ui.paypal_start(request, "generic_10", csrf_token=paypal_ui.csrf_token_for_request(request))
    assert error.value.status_code == 403
    assert billing_ui._link_refusal(None, 5, "winery") == "Vendite Link non attive."


# ---------------------------------------------------------------- vecchio pacchetto


@pytest.mark.parametrize("role", ROLES)
def test_the_old_pack_is_refused_even_if_sent_directly(monkeypatch, role):
    state = _install(monkeypatch, switches={"link_sales_it": True}, profile=COMPANY, role=role)
    request = _request("/paypal/start", "POST")
    with pytest.raises(HTTPException) as error:
        paypal_ui.paypal_start(request, "unlimited", csrf_token=paypal_ui.csrf_token_for_request(request))
    assert error.value.status_code == (403 if role == "business" else 400)
    assert state["queries"] == [] and state["posts"] == []
