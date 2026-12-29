"""Crediti e piani: la pagina propone solo ciò che il pagamento accetta e l'assistenza riceve il servizio scelto."""
from __future__ import annotations

import re

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from qrfacile_app import auth_core, billing_ui, legal_pages, module_plan_ui, paypal_ui, pricing_config
from qrfacile_app.module_plans import CATALOG
from tests.test_billing_paypal_checkout import _request
from tests.test_g4_admin_avvisi import SPENTO, credits_page
from tests.test_g5_link_spento import COMPANY, OPEN, Cursor, link  # noqa: F401 - fixture condivisa
from tests.test_g6_acquisti import words
from tests.test_g6_assistenza import ASK, SERVICES
from tests.test_link_checkout_invoice import _install

WINE = ("start", "pro", "plus")


def card(html, pack):
    name = pricing_config.get_purchase_pack(pack)["name"]
    found, = [c for c in re.findall(r'(?s)<article class="billingPack.*?</article>', html)
              if f'billingPackName">{name}</div>' in c]
    return found


def live(monkeypatch, webhook):
    monkeypatch.setenv("PAYPAL_MODE", "live")
    monkeypatch.setattr(paypal_ui, "PAYPAL_WEBHOOK_ID", webhook)


# ---------------------------------------------------------------- pacchetti vino


@pytest.mark.parametrize("pack", WINE)
def test_wine_page_and_payment_agree_when_sales_are_closed(monkeypatch, pack):
    """Il pagamento rifiuta il pacchetto: la pagina non deve proporre l'acquisto."""
    state = _install(monkeypatch, switches={"link_sales_it": True}, profile=COMPANY, role="winery")
    monkeypatch.setattr(paypal_ui, "PAYPAL_MODE", "live")
    live(monkeypatch, "")
    request = _request("/paypal/start", "POST")
    request.scope["headers"][0] = (b"host", b"qrfacile.it")
    request.app.state.app_base_url = "https://www.qrfacile.it"
    with pytest.raises(HTTPException) as error:
        paypal_ui.paypal_start(request, pack, billing_winery_id=0, csrf_token=paypal_ui.csrf_token_for_request(request),
                               fiscal_confirmation="IT_ORDINARY")
    assert (error.value.status_code, error.value.detail) == (403, "Acquisto Live non disponibile")
    assert state["posts"] == [] and not any("INSERT INTO orders" in q for q, _ in state["queries"])

    html = credits_page(monkeypatch, "winery", link=False)
    shown = card(html, pack)
    assert "<form" not in shown and "<button" not in shown and "/paypal/start" not in shown
    assert re.search(rf'<a [^>]*href="/support\?subject={pack}"[^>]*>{ASK}</a>', shown)
    assert "questo pacchetto non si acquista online" in shown
    assert f'billingPackPrice">{pricing_config.get_purchase_pack(pack)["price"]}</div>' in shown
    for private in ("webhook", "PAYPAL_", "Live non disponibile", "configura"):
        assert private.lower() not in words(html).lower(), private


@pytest.mark.parametrize("mode, webhook", [("live", "prova"), ("sandbox", ""), ("sandbox", "prova")])
def test_wine_stays_on_sale_when_the_payment_accepts_it(monkeypatch, mode, webhook):
    live(monkeypatch, webhook)
    monkeypatch.setenv("PAYPAL_MODE", mode)
    html = credits_page(monkeypatch, "winery", link=False)
    for pack in WINE:
        shown = card(html, pack)
        assert 'action="/paypal/start"' in shown and f'name="pack" value="{pack}"' in shown and ASK not in shown


def test_wine_answer_comes_from_the_payment_check(monkeypatch):
    """Nessuna regola copiata: se il controllo del pagamento rifiuta un solo pacchetto, cambia solo quello."""
    live(monkeypatch, "prova")

    def gate(_cur, pack, _uid):
        if pack == "pro":
            raise HTTPException(403, "motivo interno")

    monkeypatch.setattr(paypal_ui, "_live_checkout_gate", gate)
    html = credits_page(monkeypatch, "winery", link=False)
    assert [ASK in card(html, pack) for pack in WINE] == [False, True, False]
    assert "motivo interno" not in html


@pytest.mark.parametrize("webhook", ["", "prova"])
def test_the_studio_advice_does_not_promise_a_closed_purchase(monkeypatch, webhook):
    live(monkeypatch, webhook)
    credits_page(monkeypatch, "winery", link=False)  # prepara la pagina; qui sotto si aggiunge solo il consiglio
    monkeypatch.setattr(billing_ui, "_recommended_pack_from_invite", lambda *a, **k: "pro")
    app = FastAPI()
    app.include_router(billing_ui.router)
    text = words(TestClient(app, cookies={auth_core.COOKIE: "prova"}).get("/app/billing").text)
    assert "Piano consigliato dallo Studio:" in text
    assert ("Puoi acquistare questo pacchetto" in text) is bool(webhook)


# ---------------------------------------------------------------- testo per le aziende


@pytest.mark.parametrize("on", [False, True])
def test_companies_do_not_read_about_wine(monkeypatch, on):
    monkeypatch.setenv("PAYPAL_MODE", "live")
    html = credits_page(monkeypatch, "business", link=on)
    text = words(html[html.index('<section class="billingWrap">'):])
    for wrong in ("vino", "bottiglie", "lotti", "lotto", "cantina", "Studi ", "25 anni", "assistiti"):
        assert wrong not in text, wrong
    assert "QR Link" in text and "siti, PDF e altri contenuti" in text
    for title in ("Come funzionano i crediti", "Ordini", "Movimenti crediti"):
        assert title in text
    assert (text.count(SPENTO) >= 1) is not on
    assert re.search(r'(?s)billingGeneric">.*?<b>1</b>', html)


@pytest.mark.parametrize("role", ["winery", "studio", "collaborator", "admin"])
def test_the_others_still_read_about_wine(monkeypatch, role):
    monkeypatch.setenv("PAYPAL_MODE", "live")
    text = words(credits_page(monkeypatch, role, link=False))
    for kept in ("Nuovi crediti QR vino senza scadenza", "Paghi il QR una volta", "Tutte le bottiglie della referenza",
                 "Studi e gestione multi-cantina", "10 anni = 1 credito"):
        assert kept in text, kept


# ---------------------------------------------------------------- l'assistenza riceve il servizio


@pytest.mark.parametrize("role", ["winery", "studio", "collaborator", "admin"])
def test_support_links_carry_the_chosen_service(monkeypatch, role):
    live(monkeypatch, "")
    html = credits_page(monkeypatch, role, link=False)
    expected = [*(WINE if role == "winery" else ()), *SERVICES]
    assert re.findall(rf'href="([^"]*)"[^>]*>{ASK}</a>', html) == [f"/support?subject={pack}" for pack in expected]


@pytest.mark.parametrize("sku", list(CATALOG))
def test_foreign_plan_link_carries_the_plan(monkeypatch, link, sku):  # noqa: F811
    link(True)
    live(monkeypatch, "prova")
    monkeypatch.setattr(paypal_ui.pass_checkout, "checkout_enabled", lambda mode: True)
    monkeypatch.setattr("qrfacile_app.smartcard_sales.enabled", lambda mode: True)
    foreign = Cursor(**{**OPEN, "billing_profiles": {**COMPANY, "country": "FR", "vat_number": "FR12345678903"}})
    reason = module_plan_ui.refusal(foreign, 5, sku)
    assert f'<a href="/support?subject=pass_{sku}">scrivi all’assistenza</a>' in reason


@pytest.mark.parametrize("code", [*WINE, *SERVICES, *(f"pass_{sku}" for sku in CATALOG), "codice-mai-visto", ""])
def test_support_opens_with_any_service(code):
    """Vale sia prima sia dopo che /support impara questi codici."""
    app = FastAPI()
    app.include_router(legal_pages.router)
    answer = TestClient(app).get("/support", params={"subject": code})
    assert answer.status_code == 200 and "Supporto e assistenza" in answer.text and "info@enolab.it" in answer.text
    assert "codice-mai-visto" not in answer.text
