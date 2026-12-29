"""Prezzi: chi non può comprare i pacchetti vino lo legge prima di premere, e chi è già entrato trova la sua area."""
from __future__ import annotations

import re
from html import unescape

import pytest
from fastapi import HTTPException

from qrfacile_app import auth_core, paypal_ui, pricing_config, pricing_ui
from qrfacile_app.checkout_ui import paypal_checkout_form
from tests.test_billing_paypal_checkout import _request
from tests.test_g6_sito_accesso import ACCEDI, AREA, AREE, browser, stato, utente  # noqa: F401 - fixture compresa
from tests.test_link_checkout_invoice import _install

PACCHETTI = [chiave for chiave, _ in pricing_config.list_qr_packs()]
PREVENTIVO = "Chiedi un preventivo all’assistenza"
AZIENDA = "non si può ancora acquistare con un account azienda"
CHIUSO, ASSISTENZA = "Per ora questo pacchetto non si acquista online", "Chiedi all’assistenza"
REGISTRATI = ("href='/register-winery'>Registrati come Cantina</a>", "href='/register-studio'>Registrati come Studio Grafico</a>")


def pagina(stato, ruolo):  # noqa: F811
    """/pricing come la vede questo ruolo; «visitatore» non ha una sessione."""
    stato.utente = None if ruolo == "visitatore" else utente(ruolo)
    risposta = browser("" if ruolo == "visitatore" else "buona").get("/pricing")
    assert risposta.status_code == 200
    return risposta


def schede(html):
    """Una scheda per pacchetto, nell'ordine del listino."""
    trovate = re.findall(r'<article class="priceCard.*?</article>', html, re.S)
    assert len(trovate) == len(PACCHETTI) == 3
    return dict(zip(PACCHETTI, trovate, strict=True))


def parole(html):
    return " ".join(unescape(re.sub(r"<[^>]+>", " ", html)).split())


def alternativa(scheda):
    """Al posto del pagamento c'è un solo collegamento: (testo, arrivo)."""
    assert "<form" not in scheda and "<button" not in scheda and "Acquista" not in scheda
    (collegamento,) = re.findall(r'<a\b[^>]*href="([^"]*)"[^>]*>(.*?)</a>', scheda)
    return collegamento[1], collegamento[0]


@pytest.fixture(params=["prova", "reale"])
def vendite_aperte(request, monkeypatch):
    monkeypatch.setenv("PAYPAL_MODE", "live" if request.param == "reale" else "sandbox")
    monkeypatch.setattr(paypal_ui, "PAYPAL_WEBHOOK_ID", "prova" if request.param == "reale" else "")


@pytest.fixture
def vendite_chiuse(monkeypatch):
    monkeypatch.setenv("PAYPAL_MODE", "live")
    monkeypatch.setattr(paypal_ui, "PAYPAL_WEBHOOK_ID", "")


# --- pacchetti vino ---------------------------------------------------------------------------


@pytest.mark.parametrize("ruolo, arrivo", [("visitatore", 'method="get" action="/login"'), ("winery", 'method="post" action="/paypal/start"')])
def test_visitatore_e_cantina_comprano_come_sempre(stato, vendite_aperte, ruolo, arrivo):  # noqa: F811
    for chiave, scheda in schede(pagina(stato, ruolo).text).items():
        assert re.findall(r"<button[^>]*data-paypal-submit[^>]*>\s*(.*?)\s*</button>", scheda) == ["Acquista"]
        assert " disabled" not in scheda and arrivo in scheda and f'name="pack" value="{chiave}"' in scheda
        assert "condizioni di acquisto" in scheda and 'class="note"' not in scheda


def test_il_modulo_del_visitatore_e_identico_a_quello_comune(stato, vendite_aperte):  # noqa: F811
    richiesta = _request("/pricing")
    richiesta.scope["headers"] = []
    for chiave, scheda in schede(pagina(stato, "visitatore").text).items():
        risalto = "primary" if pricing_config.QR_PACKS[chiave].get("highlight") else ""
        assert paypal_checkout_form(richiesta, pack=chiave, button_label="Acquista", button_class=f"priceBtn {risalto}") in scheda


@pytest.mark.parametrize("link", [True, False])
def test_l_azienda_legge_che_non_puo_comprare(stato, vendite_aperte, link):  # noqa: F811
    stato.accesi = {"link", "link_sales_it"} if link else set()
    for chiave, scheda in schede(pagina(stato, "business").text).items():
        assert AZIENDA in parole(scheda)
        assert alternativa(scheda) == (ASSISTENZA, f"/support?subject={chiave}")


@pytest.mark.parametrize("ruolo", ["studio", "collaborator", "admin"])
def test_gli_altri_ruoli_leggono_che_si_chiede_un_preventivo(stato, vendite_aperte, ruolo):  # noqa: F811
    for scheda in schede(pagina(stato, ruolo).text).values():
        assert alternativa(scheda)[0] == PREVENTIVO


@pytest.mark.parametrize("pacchetto", PACCHETTI)
@pytest.mark.parametrize("ruolo", AREE)
def test_la_pagina_dice_quello_che_fa_il_pagamento(stato, monkeypatch, ruolo, pacchetto):  # noqa: F811
    """Stessa domanda alla pagina e al server: se uno dei due cambia regola, la prova fallisce."""
    monkeypatch.setenv("PAYPAL_MODE", "sandbox")
    scheda = schede(pagina(stato, ruolo).text)[pacchetto]
    archivio = _install(monkeypatch, switches={}, role=ruolo)
    richiesta = _request("/paypal/start", "POST")
    campi = dict(billing_winery_id=0, csrf_token=paypal_ui.csrf_token_for_request(richiesta), fiscal_confirmation="IT_ORDINARY")
    try:
        arrivo = paypal_ui.paypal_start(richiesta, pacchetto, **campi).headers["location"]
    except HTTPException as errore:
        assert errore.status_code == 403 and ruolo == "business"
        assert AZIENDA in parole(scheda) and alternativa(scheda)[0] == ASSISTENZA
        return
    if arrivo.startswith("/support"):
        assert ruolo != "winery" and alternativa(scheda) == (PREVENTIVO, arrivo)
        assert archivio["queries"] == [] and archivio["posts"] == []
    else:
        assert ruolo == "winery" and 'action="/paypal/start"' in scheda


@pytest.mark.parametrize("ruolo", ["visitatore", "winery"])
def test_a_vendite_chiuse_nessuno_trova_acquista(stato, vendite_chiuse, ruolo):  # noqa: F811
    for chiave, scheda in schede(pagina(stato, ruolo).text).items():
        with pytest.raises(HTTPException) as rifiuto:
            paypal_ui._live_checkout_gate(None, chiave, 7)
        assert rifiuto.value.status_code == 403
        assert CHIUSO in parole(scheda) and str(rifiuto.value.detail) not in parole(scheda)
        assert alternativa(scheda) == (ASSISTENZA, f"/support?subject={chiave}")


@pytest.mark.parametrize("ruolo, testo", [("business", AZIENDA), ("studio", PREVENTIVO), ("collaborator", PREVENTIVO), ("admin", PREVENTIVO)])
def test_a_vendite_chiuse_resta_il_motivo_di_ogni_ruolo(stato, vendite_chiuse, ruolo, testo):  # noqa: F811
    for scheda in schede(pagina(stato, ruolo).text).values():
        assert testo in parole(scheda) and alternativa(scheda)


def test_prezzi_e_iva_sono_uguali_per_tutti(stato, vendite_aperte):  # noqa: F811
    def importi(ruolo):
        return [re.findall(r'<div class="priceValue">.*?</p>', scheda, re.S) for scheda in schede(pagina(stato, ruolo).text).values()]

    attesi = importi("visitatore")
    assert all(len(x) == 1 and "IVA italiana inclusa" in x[0] for x in attesi)
    assert all(importi(ruolo) == attesi for ruolo in AREE)


# --- testata ----------------------------------------------------------------------------------


@pytest.mark.parametrize("ruolo, area", AREE.items())
def test_chi_e_entrato_trova_la_sua_area(stato, ruolo, area):  # noqa: F811
    risposta = pagina(stato, ruolo)
    assert f'<a class="btn" href="{area}">{AREA}</a>' in risposta.text
    assert not re.search(r"href=[\"']/login", risposta.text)
    assert not any(voce in risposta.text for voce in REGISTRATI)
    assert risposta.headers["cache-control"] == "private, no-store"
    assert "cookie" in risposta.headers["vary"].lower()
    assert "ada@example.test" not in risposta.text


@pytest.mark.parametrize("sessione, esiste", [("", True), ("scaduta", True), ("buona", False)], ids=["visitatore", "scaduta", "senza-utente"])
def test_chi_non_e_entrato_trova_accedi(stato, monkeypatch, sessione, esiste):  # noqa: F811
    monkeypatch.setenv("PAYPAL_MODE", "sandbox")
    stato.utente = utente("studio") if esiste else None
    risposta = browser(sessione).get("/pricing")
    assert risposta.status_code == 200 and ACCEDI in risposta.text.replace("'", '"') and AREA not in risposta.text
    assert "cookie" in risposta.headers["vary"].lower() and PREVENTIVO not in risposta.text
    assert all("data-paypal-submit" in scheda for scheda in schede(risposta.text).values())


def test_senza_database_i_prezzi_restano_aperti(stato, monkeypatch):  # noqa: F811
    def guasto(_token):
        raise RuntimeError("database spento")

    monkeypatch.setattr(auth_core, "_session_user_id", guasto)
    risposta = browser("buona").get("/pricing")
    assert risposta.status_code == 200 and ACCEDI in risposta.text.replace("'", '"')


def test_chi_deve_verificare_l_email_va_alla_verifica(stato):  # noqa: F811
    stato.utente = utente(email_verified=0)
    assert f'href="/verify-email-required?next=/app/dashboard">{AREA}</a>' in browser("buona").get("/pricing").text


def test_la_regola_delle_aziende_e_quella_comune():
    assert pricing_ui.business_refused is paypal_ui.business_refused
