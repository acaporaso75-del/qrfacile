"""Pannello dell'amministratore: importi e date in italiano, parole semplici, incassi al lordo, secondo fattore debole, 409 di Shield."""
import base64
import re
import warnings
from collections import defaultdict
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from passlib.exc import PasslibSecurityWarning
from passlib.totp import TOTP
from test_g4_accesso_vino_nuovo import mondo  # noqa: F401 - e' una fixture condivisa
from test_g5_admin_cantina import conta
from test_g9_stalli import approva  # noqa: F401 - e' una fixture condivisa
from test_g9_testi import fake_pg, quiet_menu, words  # noqa: F401 - quiet_menu e' una fixture automatica
from test_g10_shield import INVII, NON_PRONTO, SBAGLIATO, fattore, riconosciuto, rifiutato  # noqa: F401 - due sono fixture
from test_g10_verifica_aspetto import pagina_crediti
from test_g10_verifica_shield import quarto  # noqa: F401 - e' una fixture condivisa

from qrfacile_app import admin_credits_ui, admin_home_ui, admin_invoice_handoff_ui, admin_otp, admin_paypal_webhooks_ui
from qrfacile_app.shield import wine as shield

GERGO = re.compile(r"\b(?:console|reset|logout|tot|30gg|webhook|provider|snapshot|smtp|migrazione|delta|reason)\b|QRFACILE_", re.I)
COL_PUNTO = re.compile(r"\d\.\d\d ?€|€ ?\d+\.\d\d\b")


def da_admin(monkeypatch, modulo, righe=()):
    monkeypatch.setattr(modulo, "pg", fake_pg(righe))
    monkeypatch.setattr(modulo, "require_any_role", lambda *a: {"id": 1, "role": "admin", "email": "a@example.test"})


def corpo(html):
    """Il testo della pagina senza il menu laterale, che e' di un altro file."""
    return words(re.sub(r"<aside\b.*?</aside>", " ", html, flags=re.S))


# ---------------------------------------------------------------- pannello e incassi


@pytest.mark.parametrize("disponibile", [True, False])
def test_the_panel_is_in_italian_and_says_the_takings_are_gross(monkeypatch, disponibile):
    numeri = defaultdict(int, orders_revenue_available=disponibile, legacy_revenue_available=True, revenue_live_eur=1234.5, revenue_legacy_eur=0.1)
    da_admin(monkeypatch, admin_home_ui)
    monkeypatch.setattr(admin_home_ui, "_kpi", lambda cur: numeri)
    monkeypatch.setattr(admin_home_ui, "_get_active_winery_id", lambda *a: None)
    testo = corpo(admin_home_ui.admin_home(SimpleNamespace(), "").body.decode())
    assert not GERGO.search(testo) and not COL_PUNTO.search(testo), testo
    assert "Pannello di amministrazione" in testo and "negli ultimi 30 giorni" in testo and "0,10€" in testo
    assert ("1234,50€" in testo) is disponibile
    assert ("al lordo di eventuali rimborsi" in testo) is disponibile
    assert ("manca un aggiornamento del database" in testo) is not disponibile


# ---------------------------------------------------------------- crediti


@pytest.mark.parametrize("istante, letto", [
    (1700000000, "14/11/2023 alle 23:13"), (1720000000, "03/07/2024 alle 11:46"), (1735686000, "01/01/2025 alle 00:00"), (0, "-"), (None, "-")])
def test_credit_dates_are_italian_whatever_the_server_clock(istante, letto):
    assert admin_credits_ui._fmt_ts(istante) == letto


def test_the_credit_page_has_no_english_words_or_codes(monkeypatch):
    testo = corpo(pagina_crediti(monkeypatch))
    assert "14/11/2023 alle 23:13" in testo and "ruolo: Cantina" in testo
    assert not GERGO.search(testo) and not re.search(r"\bwinery\b|\btest\b", testo.replace("example.test", "")), testo


# ---------------------------------------------------------------- avvisi PayPal


@pytest.mark.parametrize("cambi, frasi", [
    ({}, ("Pagamento rimborsato", "pagamento: Prova", "Motivo: da controllare a mano su PayPal", "Ricevuto: 01/07/2026 alle 12:30")),
    ({"event_type": "ALTRO.TIPO", "failure_code": "codice_nuovo", "payment_environment": None},
     ("Altro avviso di PayPal", "Nome dell'avviso su PayPal: ALTRO.TIPO", "pagamento: Non indicato", "Motivo: codice_nuovo")),
    ({"verification_status": "ignored", "failure_code": None}, ("Nessuna azione", "Motivo: -")),
    ({"verification_status": "verified", "received_at": None}, ("Ricevuto", "Ricevuto: —")),
])
def test_paypal_notices_are_explained_in_italian(monkeypatch, cambi, frasi):
    riga = {"id": 14, "event_type": "PAYMENT.CAPTURE.REFUNDED", "payment_environment": "sandbox", "verification_status": "manual_review",
            "order_id": None, "failure_code": "payment_state_requires_review", "reviewed_at": None, "review_resolution": None,
            "received_at": datetime(2026, 7, 1, 10, 30, tzinfo=timezone.utc), **cambi}
    da_admin(monkeypatch, admin_paypal_webhooks_ui, [riga])
    testo = corpo(admin_paypal_webhooks_ui.paypal_webhooks_page(SimpleNamespace(), "all").body.decode())
    assert all(frase in testo for frase in frasi), testo
    assert not GERGO.search(testo) and "sandbox" not in testo


# ---------------------------------------------------------------- fatturazione


@pytest.mark.parametrize("indirizzo", ["", "non-un-indirizzo", "ufficio@example.test"])
def test_the_invoice_page_says_in_plain_words_what_is_missing(monkeypatch, indirizzo):
    monkeypatch.setenv("QRFACILE_INVOICE_TO", indirizzo)
    monkeypatch.delenv("QRFACILE_INVOICE_CC", raising=False)
    da_admin(monkeypatch, admin_invoice_handoff_ui)
    testo = corpo(admin_invoice_handoff_ui.invoice_handoff_page(SimpleNamespace(cookies={})).body.decode())
    assert not GERGO.search(testo.replace("QRFACILE ·", "")), testo
    assert ("Manca l'indirizzo email di chi fa le fatture" in testo) is ("@" not in indirizzo)


def test_invoice_errors_have_no_jargon():
    assert not [frase for frase in admin_invoice_handoff_ui._ERRORS.values() if GERGO.search(frase)]


# ---------------------------------------------------------------- secondo fattore


def in_base32(byte):
    return base64.b32encode(byte).decode().rstrip("=")


DEBOLI = {"solo-uguali": "=" * 32, "solo-trattini": "-" * 32, "una-lettera-ripetuta": "A" * 32, "altra-lettera-ripetuta": "bbbb " * 8,
          "corta": in_base32(bytes(range(10))), "appena-corta": in_base32(bytes(range(15)))}


@INVII
@pytest.mark.parametrize("chiave", DEBOLI.values(), ids=DEBOLI)
def test_a_weak_key_is_refused_like_an_empty_one(riconosciuto, fattore, invio, chiave, capfd):  # noqa: F811
    fattore.chiave.write_text(chiave, encoding="ascii")
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", PasslibSecurityWarning)  # qui la chiave debole e' voluta
        codice = TOTP(chiave).generate().token
    assert not admin_otp.ready(9) and not admin_otp.accept(9, codice)
    detto = rifiutato(invio, "123456")
    assert NON_PRONTO in detto and SBAGLIATO not in detto
    with pytest.raises(ValueError) as errore:
        admin_otp._totp(9)
    uscita = capfd.readouterr()
    assert all(chiave.strip() not in testo for testo in (detto, str(errore.value), uscita.out, uscita.err))


@pytest.mark.parametrize("chiave", [in_base32(bytes(range(16))), in_base32(bytes(range(20))), None], ids=["128-bit", "160-bit", "creata-dalla-libreria"])
def test_keys_of_the_standard_length_still_work(fattore, chiave):  # noqa: F811
    chiave = chiave or TOTP.new().base32_key
    fattore.chiave.write_text(f"{chiave}\n", encoding="ascii")
    assert admin_otp.ready(9) and admin_otp.accept(9, TOTP(chiave).generate().token)


# ---------------------------------------------------------------- 409 di Shield


@pytest.mark.integration
def test_the_refusal_is_true_also_when_the_event_was_closed(mondo, approva, quarto, monkeypatch):  # noqa: F811
    assert approva()
    pronto = shield.candidate

    def poi_chiuso(*valori):
        esito = pronto(*valori)
        mondo.db.execute("UPDATE shield_events SET closed_at=now(),closed_by=1")
        return esito

    monkeypatch.setattr(shield, "candidate", poi_chiuso)
    with pytest.raises(HTTPException) as rifiuto:
        approva()
    assert rifiuto.value.status_code == 409 and conta(mondo, "shield_wine_labels") == 1
    assert "oppure è stato chiuso l’incidente di una tua approvazione precedente" in rifiuto.value.detail
    assert "non è stata salvata" in rifiuto.value.detail
