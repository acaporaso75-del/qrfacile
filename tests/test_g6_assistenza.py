"""Servizi di assistenza nei crediti: se il pagamento sarebbe rifiutato si chiede all'assistenza; in prova si paga come prima."""
from __future__ import annotations

import re

import pytest
from fastapi import HTTPException

from qrfacile_app import paypal_ui, pricing_config
from tests.test_billing_paypal_checkout import _request
from tests.test_g4_admin_avvisi import credits_page
from tests.test_g5_link_spento import COMPANY
from tests.test_link_checkout_invoice import _install

SERVICES = ("assistenza_start", "assistenza_completa", "assistenza_continuativa")
ASK = "Chiedi all’assistenza"


def cards(html):
    """{servizio: scheda} nell'ordine della pagina."""
    found = re.findall(r'(?s)<article class="billingPack.*?</article>', html)
    names = {pack: pricing_config.get_purchase_pack(pack)["name"] for pack in SERVICES}
    return {pack: card for pack, name in names.items() for card in found if f'billingPackName">{name}</div>' in card}


@pytest.mark.parametrize("webhook", ["prova", ""])
@pytest.mark.parametrize("role", ["winery", "studio", "collaborator", "admin"])
def test_live_services_are_asked_to_support(monkeypatch, role, webhook):
    monkeypatch.setenv("PAYPAL_MODE", "live")
    monkeypatch.setattr(paypal_ui, "PAYPAL_WEBHOOK_ID", webhook)
    shown = cards(credits_page(monkeypatch, role, link=False))
    assert tuple(shown) == SERVICES
    for pack, card in shown.items():
        assert re.search(rf'<a [^>]*href="/support\?subject={pack}"[^>]*>{ASK}</a>', card), pack
        assert "non si acquista online" in card
        assert "<form" not in card and "<button" not in card and "/paypal/start" not in card
        assert f'billingPackPrice">{pricing_config.get_purchase_pack(pack)["price"]}</div>' in card


@pytest.mark.parametrize("role", ["winery", "studio", "collaborator", "admin"])
def test_sandbox_services_are_unchanged(monkeypatch, role):
    monkeypatch.setenv("PAYPAL_MODE", "sandbox")
    shown = cards(credits_page(monkeypatch, role, link=False))
    assert tuple(shown) == SERVICES
    for pack, card in shown.items():
        assert 'action="/paypal/start"' in card and f'name="pack" value="{pack}"' in card and "Acquista ora" in card
        assert ASK not in card and "/support" not in card


@pytest.mark.parametrize("mode", ["live", "sandbox"])
def test_companies_still_see_no_service(monkeypatch, mode):
    monkeypatch.setenv("PAYPAL_MODE", mode)
    html = credits_page(monkeypatch, "business", link=False)
    assert cards(html) == {} and ASK not in html


def test_the_answer_comes_from_the_payment_check(monkeypatch):
    """Nessuna regola copiata nella pagina: decide il controllo del pagamento."""
    monkeypatch.setenv("PAYPAL_MODE", "live")
    monkeypatch.setattr(paypal_ui, "_live_checkout_gate", lambda *a: None)
    html = credits_page(monkeypatch, "winery", link=False)
    assert ASK not in html and all('action="/paypal/start"' in card for card in cards(html).values())


@pytest.mark.parametrize("pack", SERVICES)
@pytest.mark.parametrize("role", ["winery", "studio", "collaborator", "admin"])
def test_live_payment_still_refuses_services(monkeypatch, role, pack):
    state = _install(monkeypatch, switches={"link_sales_it": True}, profile=COMPANY, role=role)
    monkeypatch.setattr(paypal_ui, "PAYPAL_MODE", "live")
    monkeypatch.setattr(paypal_ui, "PAYPAL_WEBHOOK_ID", "prova")
    request = _request("/paypal/start", "POST")
    request.scope["headers"][0] = (b"host", b"qrfacile.it")
    request.app.state.app_base_url = "https://www.qrfacile.it"
    with pytest.raises(HTTPException) as error:
        paypal_ui.paypal_start(request, pack, billing_winery_id=0, csrf_token=paypal_ui.csrf_token_for_request(request),
                               fiscal_confirmation="IT_ORDINARY")
    assert (error.value.status_code, error.value.detail) == (403, "Acquisto Live non disponibile")
    assert state["posts"] == [] and not any("INSERT INTO orders" in q for q, _ in state["queries"])
