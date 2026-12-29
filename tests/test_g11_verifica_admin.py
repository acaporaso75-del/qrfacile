"""Verifica indipendente del pannello dell'amministratore: stesse cifre, stati distinti, ora italiana, incassi al lordo, chiave, 409."""
import ast
import base64
import inspect
import logging
import os
import random
import re
import time
import traceback
import warnings
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from passlib.totp import TOTP
from test_g4_accesso_vino_nuovo import mondo  # noqa: F401 - e' una fixture condivisa
from test_g5_admin_cantina import conta
from test_g9_stalli import approva  # noqa: F401 - e' una fixture condivisa
from test_g9_testi import fake_pg, quiet_menu, words  # noqa: F401 - quiet_menu e' una fixture automatica
from test_g10_verifica_shield import fattore, quarto, ripetizioni  # noqa: F401 - due sono fixture

from qrfacile_app import admin_credits_ui, admin_home_ui, admin_otp, admin_paypal_webhooks_ui, paypal_ui
from qrfacile_app.db import pg
from qrfacile_app.services import invoice_handoff
from qrfacile_app.shield import events, mode
from qrfacile_app.shield import wine as shield

# ---------------------------------------------------------------- importi: la stessa cifra di prima

CENTESIMI = [0, 1, 5, 9, 10, 99, 100, 101, 999, 1000, 12078, 99999, 100000, 123456789, 2**31 - 1, 10**12 + 7]
CENTESIMI += [-c for c in CENTESIMI] + random.Random(11).sample(range(-10**9, 10**9), 3000)


def test_every_amount_keeps_its_digits():
    for c in CENTESIMI:
        prima = f"{c / 100:.2f}"
        for valore in (c / 100, float(Decimal(c)) / 100.0, Decimal(c) / 100):
            assert admin_home_ui._eur(valore) == prima.replace(".", ",") + "€", c
        assert invoice_handoff._euro(c) == "€ " + prima.replace(".", ","), c


@pytest.mark.parametrize("riga", [None, {}, dict.fromkeys(("live_cents", "sandbox_cents", "manual_cents", "unknown_cents", "s")),
                                  dict.fromkeys(("live_cents", "sandbox_cents", "manual_cents", "unknown_cents", "s"), Decimal(0))])
def test_missing_totals_are_zero(monkeypatch, riga):
    colonne = [{"column_name": c} for c in ("amount_cents", "status", "payment_environment")]
    cur = SimpleNamespace(execute=lambda *a: None, fetchall=lambda: colonne, fetchone=lambda: riga)
    numeri = defaultdict(int)
    admin_home_ui._load_revenue_kpi(cur, numeri)
    monkeypatch.setattr(admin_home_ui, "pg", fake_pg())
    monkeypatch.setattr(admin_home_ui, "require_any_role", lambda *a: {"id": 1, "role": "admin", "email": "a@example.test"})
    monkeypatch.setattr(admin_home_ui, "_kpi", lambda cur: numeri)
    monkeypatch.setattr(admin_home_ui, "_get_active_winery_id", lambda *a: None)
    testo = words(admin_home_ui.admin_home(SimpleNamespace(), "").body.decode())
    assert testo.count("0,00€") == 5


# ---------------------------------------------------------------- avvisi PayPal

CATTIVO = "<img src=x onerror=alert(1)>\"'"


def avvisi(monkeypatch, *cambi):
    base = {"id": 14, "event_type": "PAYMENT.CAPTURE.DENIED", "payment_environment": "live", "verification_status": "manual_review",
            "order_id": 7, "failure_code": None, "reviewed_at": None, "review_resolution": None,
            "received_at": datetime(2026, 7, 1, 10, 30, tzinfo=timezone.utc)}
    monkeypatch.setattr(admin_paypal_webhooks_ui, "pg", fake_pg([base | c for c in cambi]))
    monkeypatch.setattr(admin_paypal_webhooks_ui, "require_any_role", lambda *a: {"id": 1, "role": "admin", "email": "a@example.test"})
    html = admin_paypal_webhooks_ui.paypal_webhooks_page(SimpleNamespace(), "all").body.decode()
    return re.findall(r"<article\b.*?</article>", html, re.S), html


def scritte(modulo, funzione):
    albero = ast.parse(inspect.getsource(getattr(modulo, funzione)))
    return {n.value for n in ast.walk(albero) if isinstance(n, ast.Constant) and isinstance(n.value, str)}


def test_every_notice_the_app_handles_has_its_own_name():
    nel_codice = {s for s in scritte(paypal_ui, "_process_webhook") if re.fullmatch(r"[A-Z]+(\.[A-Z-]+){2}", s)}
    gestiti = nel_codice | paypal_ui._PAYPAL_MANUAL_REVIEW_EVENTS
    assert len(gestiti) == 6 and gestiti == set(admin_paypal_webhooks_ui._EVENTS)
    motivi = {"order_not_found", "order_conditions_unavailable", "capture_mismatch", "payment_state_requires_review"}
    assert motivi <= scritte(paypal_ui, "_process_webhook") | {"payment_state_requires_review"}
    assert motivi == set(admin_paypal_webhooks_ui._REASONS)
    for parole in (admin_paypal_webhooks_ui._EVENTS, admin_paypal_webhooks_ui._REASONS, admin_paypal_webhooks_ui._RESOLUTION_LABELS):
        assert len(set(parole.values())) == len(parole)
    assert set(admin_paypal_webhooks_ui._RESOLUTION_LABELS) == admin_paypal_webhooks_ui._RESOLUTIONS


def test_different_states_are_never_shown_alike(monkeypatch):
    stati = ("received", "verified", "processed", "ignored", "manual_review")
    schede, _ = avvisi(monkeypatch, *({"verification_status": s} for s in stati))
    pillole = [re.search(r"<span class='pill[^>]*>(.*?)</span>", s).group(1) for s in schede]
    assert len(set(pillole)) == len(stati), pillole
    assert [("Registra revisione" in s) for s in schede] == [False, False, False, False, True]


@pytest.mark.parametrize("campo", ["event_type", "payment_environment", "verification_status", "failure_code", "review_resolution"])
@pytest.mark.parametrize("valore", [CATTIVO, "MAI.VISTO", "", None])
def test_unknown_values_are_shown_as_plain_text(monkeypatch, campo, valore):
    rivisto = {"reviewed_at": datetime(2026, 7, 2, tzinfo=timezone.utc)} if campo == "review_resolution" else {}
    (scheda,), html = avvisi(monkeypatch, {campo: valore, **rivisto})
    assert "<img src=x" not in html
    if valore:
        assert valore.lower() in words(scheda).lower() if valore == "MAI.VISTO" else "&lt;img src=x onerror=alert(1)&gt;" in scheda


# ---------------------------------------------------------------- date


ORE = [("2026-03-29T00:59:59", "29/03/2026 alle 01:59"), ("2026-03-29T01:00:00", "29/03/2026 alle 03:00"),
       ("2026-10-25T00:59:59", "25/10/2026 alle 02:59"), ("2026-10-25T01:00:00", "25/10/2026 alle 02:00"),
       ("2026-12-31T23:00:00", "01/01/2027 alle 00:00"), ("2026-06-30T22:00:00", "01/07/2026 alle 00:00")]


@pytest.mark.skipif(not hasattr(time, "tzset"), reason="serve cambiare il fuso del processo")
@pytest.mark.parametrize("fuso", ["UTC", "America/New_York", "Asia/Tokyo"])
@pytest.mark.parametrize("utc, atteso", ORE)
def test_dates_are_italian_on_both_sides_of_the_clock_change(monkeypatch, fuso, utc, atteso):
    momento = datetime.fromisoformat(utc).replace(tzinfo=timezone.utc)
    vecchio = os.environ.get("TZ")
    try:
        os.environ["TZ"] = fuso
        time.tzset()
        assert admin_credits_ui._fmt_ts(int(momento.timestamp())) == atteso
        # PostgreSQL puo' restituire lo stesso istante in un altro fuso.
        for ore in (0, 2, -5):
            (scheda,), _ = avvisi(monkeypatch, {"received_at": momento.astimezone(timezone(timedelta(hours=ore)))})
            assert f"Ricevuto: {atteso}" in words(scheda)
    finally:
        os.environ.pop("TZ")
        if vecchio is not None:
            os.environ["TZ"] = vecchio
        time.tzset()


# ---------------------------------------------------------------- rimborsi e ordini, con il vero gestore degli avvisi


def ordine(mondo, stato, centesimi=12078):  # noqa: F811
    return mondo.uno("""INSERT INTO orders (user_id,billing_winery_id,pack,amount_cents,currency,status,paypal_order_id,created_at,payment_environment)
                        VALUES (%s,%s,'start',%s,'EUR',%s,'PP-77',1,%s) RETURNING id""",
                     (mondo.mia["titolare"]["id"], mondo.mia["id"], centesimi, stato, paypal_ui.PAYPAL_MODE))


def avviso(monkeypatch, tipo, stato="COMPLETED"):
    monkeypatch.setattr(paypal_ui, "_verify_paypal_webhook", lambda *a: True)
    evento = {"event_type": tipo, "resource": {"id": "CAP-1", "status": stato, "amount": {"currency_code": "EUR", "value": "120.78"},
                                               "supplementary_data": {"related_ids": {"order_id": "PP-77"}}}}
    paypal_ui._process_webhook(b"{}", evento, f"WH-{tipo}", tipo, {})


@pytest.mark.integration
def test_a_refund_really_leaves_the_takings_gross(mondo, monkeypatch):  # noqa: F811
    numero, admin = ordine(mondo, "paid"), mondo.persona("admin")
    prima = words(mondo.apre(admin, "/admin").text)
    avviso(monkeypatch, "PAYMENT.CAPTURE.REFUNDED", "REFUNDED")
    dopo = words(mondo.apre(admin, "/admin").text)
    importi = [re.findall(r"-?\d+,\d\d€", t) for t in (prima, dopo)]
    assert "120,78€" in importi[0] and importi[0] == importi[1]
    assert "Importi al lordo di eventuali rimborsi: i soldi restituiti ai clienti non sono sottratti." in dopo
    assert mondo.uno("SELECT status FROM orders WHERE id=%s", (numero,)) == "paid"
    pagina = words(mondo.apre(admin, "/admin/paypal-webhooks").text)
    assert "Pagamento rimborsato" in pagina and "Motivo: da controllare a mano su PayPal" in pagina


@pytest.mark.integration
def test_a_payment_for_a_cancelled_order_is_left_to_review(mondo, monkeypatch):  # noqa: F811
    numero = ordine(mondo, "cancelled")
    avviso(monkeypatch, "PAYMENT.CAPTURE.COMPLETED")
    riga = mondo.db.execute("SELECT verification_status,failure_code,order_id FROM paypal_webhook_events").fetchone()
    assert riga == {"verification_status": "manual_review", "failure_code": "capture_mismatch", "order_id": numero}
    assert mondo.uno("SELECT status FROM orders WHERE id=%s", (numero,)) == "cancelled"
    # Qui importo, valuta e numero corrispondono: il motivo vero e' che l'ordine e' annullato.
    pagina = words(mondo.apre(mondo.persona("admin"), "/admin/paypal-webhooks").text)
    assert "Pagamento incassato" in pagina and f"Ordine interno: {numero}" in pagina and "Da verificare" in pagina


# ---------------------------------------------------------------- chiave del secondo fattore


def totp_di_prima(testo):
    """Copia fedele della lettura della chiave su 219a0d9: serve solo al confronto."""
    chiave = testo.strip()
    if not chiave:
        raise ValueError("Second factor key is empty")
    return TOTP(chiave)


def letta(funzione, *valori):
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        try:
            return funzione(*valori).key
        except (ValueError, TypeError):
            return None


def forme(chiave):
    imbottita = chiave + "=" * (-len(chiave) % 8)
    gruppi = " ".join(re.findall(".{1,4}", chiave))
    return (chiave, chiave.lower(), chiave.swapcase(), imbottita, imbottita.lower(), gruppi, gruppi.lower(), gruppi.replace(" ", "-"),
            f"\n\t{gruppi}\r\n", gruppi.replace(" ", "\n"))


def test_legitimate_keys_are_read_exactly_as_before(fattore):  # noqa: F811
    caso = random.Random(7)
    for lunghezza in (16, 17, 20, 25, 32, 64):
        segreto = caso.randbytes(lunghezza)
        for testo in forme(base64.b32encode(segreto).decode().rstrip("=")):
            fattore.chiave.write_bytes(testo.encode())
            assert letta(admin_otp._totp, 9) == letta(totp_di_prima, testo) == segreto, lunghezza


@pytest.mark.parametrize("scrittura", range(10))
def test_a_legitimate_key_opens_whatever_its_writing(fattore, scrittura):  # noqa: F811
    fattore.chiave.write_bytes(forme(fattore.totp.base32_key)[scrittura].encode())
    assert admin_otp.ready(9) and admin_otp.accept(9, fattore.codice())


def test_nothing_refused_before_is_accepted_now(fattore):  # noqa: F811
    caso, lette = random.Random(3), 0
    lettere = "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567abcxyz01 89=-!_\t\n"  # pragma: allowlist secret
    prove = ["".join(caso.choices(lettere[:caso.choice((32, 38, 46, len(lettere)))], k=caso.randrange(0, 70))) for _ in range(3000)]
    for testo in [*prove, "", " ", "=", "=" * 40, "-" * 40, "A" * 26, "1" * 32, "é" * 32]:
        fattore.chiave.write_bytes(testo.encode())
        ora = letta(admin_otp._totp, 9)
        assert ora is None or ora == letta(totp_di_prima, testo)
        lette += ora is not None
    assert lette > 100  # il confronto ha incontrato davvero chiavi accettate


@pytest.mark.parametrize("testo", ["JBSWY3DPEHPK3PXP", "Q" * 32, "JBSWY3DPEHPK3PXPJBSWY3DPEHPK3PX!", "JBSWY3DPEHPK3PXPJBSWY3DPE"])  # pragma: allowlist secret
def test_the_key_is_never_written_anywhere(fattore, testo, caplog, capfd):  # noqa: F811
    caplog.set_level(logging.DEBUG)
    fattore.chiave.write_text(testo)
    with warnings.catch_warnings(record=True) as avvertimenti:
        warnings.simplefilter("always")
        assert not admin_otp.ready(9) and not admin_otp.accept(9, "123456")
        with pytest.raises(ValueError) as errore:
            admin_otp._totp(9)
    uscita = capfd.readouterr()
    detto = "".join(traceback.format_exception(errore.value)) + caplog.text + uscita.out + uscita.err + "".join(str(a.message) for a in avvertimenti)
    assert testo not in detto and testo[:8] not in detto


# ---------------------------------------------------------------- Shield


def test_shield_is_off_unless_switched_on(monkeypatch):
    for nome in [n for n in os.environ if n.startswith("SHIELD_")]:
        monkeypatch.delenv(nome)
    assert mode() == "DISABLED" and not shield.enabled()
    for valore in ("", "0", "true", "yes"):
        monkeypatch.setenv("SHIELD_ENABLED", valore)
        assert mode() == "DISABLED" and not shield.enabled()


@pytest.mark.integration
def test_a_delivery_during_the_approval_saves_nothing(mondo, approva, quarto, monkeypatch):  # noqa: F811
    monkeypatch.setenv("SHIELD_MARTA_ENABLED", "1")
    assert approva()
    pronto = shield.candidate

    def poi_consegnato(*valori):
        esito = pronto(*valori)
        with pg() as db:
            assert events.dispatch(db.cursor(), lambda dati: None)
        return esito

    monkeypatch.setattr(events, "payload", lambda evento: {})
    monkeypatch.setattr(shield, "candidate", poi_consegnato)
    with pytest.raises(HTTPException) as rifiuto:
        approva()
    # Nessun'altra approvazione e nessun incidente chiuso: solo la consegna dell'evento, fatta dal processo in sottofondo.
    assert conta(mondo, "shield_wine_labels") == 1 and ripetizioni(mondo) == [1]
    assert mondo.uno("SELECT count(*) FROM shield_events WHERE closed_at IS NOT NULL") == 0
    assert rifiuto.value.status_code == 409 and "non è stata salvata" in rifiuto.value.detail
    # Il consiglio della frase resta giusto: si approva di nuovo e funziona.
    monkeypatch.setattr(shield, "candidate", pronto)
    assert approva() and conta(mondo, "shield_wine_labels") == 2
