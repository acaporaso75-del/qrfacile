"""Amministratore: ora italiana in tutte le pagine, pagamenti ripresi da PayPal nella riconciliazione, documenti e parole allineati."""
import os
import re
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import psycopg
import pytest
from psycopg.conninfo import conninfo_to_dict, make_conninfo
from test_g9_testi import fake_pg, quiet_menu, words  # noqa: F401 - quiet_menu e' una fixture automatica

from qrfacile_app import admin_customer_ui, admin_legacy_ui, admin_override_requests_ui, admin_payouts_ui, admin_paypal_webhooks_ui
from qrfacile_app.modules import abuse_ui, admin_ui
from scripts import check_payment_reconciliation

DOCS = Path(__file__).resolve().parents[1] / "docs"
UTC = timezone.utc
ISTANTI = [
    (datetime(2026, 1, 15, 12, 0, tzinfo=UTC), "15/01/2026 13:00"),
    (datetime(2026, 7, 1, 12, 0, tzinfo=UTC), "01/07/2026 14:00"),
    (datetime(2026, 12, 31, 23, 30, tzinfo=UTC), "01/01/2027 00:30"),
    # Inizio e fine dell'ora legale del 2026, un minuto prima e al cambio.
    (datetime(2026, 3, 29, 0, 59, tzinfo=UTC), "29/03/2026 01:59"),
    (datetime(2026, 3, 29, 1, 0, tzinfo=UTC), "29/03/2026 03:00"),
    (datetime(2026, 10, 25, 0, 59, tzinfo=UTC), "25/10/2026 02:59"),
    (datetime(2026, 10, 25, 1, 0, tzinfo=UTC), "25/10/2026 02:00"),
]


@pytest.fixture(params=["UTC", "America/New_York", "Europe/Rome"])
def fuso_del_server(request, monkeypatch):
    """L'ora mostrata non deve dipendere dal fuso del server."""
    if not hasattr(time, "tzset"):
        yield "locale"
        return
    monkeypatch.setenv("TZ", request.param)
    time.tzset()
    yield request.param
    monkeypatch.undo()
    time.tzset()


@pytest.mark.parametrize("istante, letto", ISTANTI)
def test_the_time_is_italian_whatever_the_server_zone_and_the_kind_of_value(fuso_del_server, istante, letto):
    epoch = int(istante.timestamp())
    altrove = istante.astimezone(timezone(timedelta(hours=-5)))
    # Senza fuso una data e' in UTC, come la salva l'app.
    for valore in (istante, altrove, istante.replace(tzinfo=None), epoch, float(epoch), str(epoch)):
        assert admin_ui.readable_time(valore) == letto, repr(valore)
        assert admin_customer_ui._fmt_ts(valore) == letto, repr(valore)


@pytest.mark.parametrize("valore", [None, "", 0, "   "])
def test_an_empty_value_is_a_dash(valore):
    assert admin_ui.readable_time(valore) == admin_customer_ui._fmt_ts(valore) == "-"


@pytest.mark.parametrize("valore", ["non una data", float("nan"), float("inf"), 10**30, date(2026, 7, 1)])
def test_an_unreadable_value_never_breaks_the_page_nor_becomes_a_wrong_date(valore):
    assert admin_ui.readable_time(valore) == "-"
    assert admin_customer_ui._fmt_ts(valore) == str(valore)[:19]


def apri(monkeypatch, modulo, righe, pagina, *altro):
    monkeypatch.setattr(modulo, "pg", fake_pg(righe))
    monkeypatch.setattr(modulo, "require_any_role", lambda *a: {"id": 1, "role": "admin", "email": "a@example.test"})
    if hasattr(modulo, "csrf_input"):
        monkeypatch.setattr(modulo, "csrf_input", lambda request: "")
    if hasattr(modulo, "_balances"):
        monkeypatch.setattr(modulo, "_balances", lambda *a: {"wine": 1, "generic": 1})
    return words(pagina(SimpleNamespace(), *altro).body.decode())


@pytest.mark.parametrize("istante, letto", ISTANTI[:3])
def test_every_page_shows_the_italian_time(monkeypatch, fuso_del_server, istante, letto):
    sblocco = {"id": 3, "wine_id": 7, "winery_id": 4, "status": "pending", "wine_name": "Falanghina", "created_at": int(istante.timestamp())}
    assert f"Data richiesta {letto}" in apri(monkeypatch, admin_override_requests_ui, [sblocco], admin_override_requests_ui.override_requests_page)
    pagamento = {"id": 5, "studio_user_id": 9, "status": "paid", "studio_email": "s@example.test", "requested_at": istante, "paid_at": None}
    testo = apri(monkeypatch, admin_payouts_ui, [pagamento], admin_payouts_ui.admin_payouts, "all")
    assert f"Richiesta il {letto}" in testo and "Pagata il -" in testo
    segnalazione = {"id": 6, "reason": "other", "created_at": istante}
    assert f"Ricevuta il {letto}" in apri(monkeypatch, abuse_ui, [segnalazione], abuse_ui.admin_reports)
    modulo = {"key": "menu", "enabled": True, "updated_at": istante}
    assert f"Ultima modifica: {letto}" in apri(monkeypatch, admin_ui, [modulo], admin_ui.modules_page)


def test_an_unlock_request_without_a_date_shows_a_dash(monkeypatch):
    riga = {"id": 3, "wine_id": 7, "winery_id": 4, "status": "pending", "wine_name": "Falanghina", "created_at": None}
    assert "Data richiesta - Dati mancanti" in apri(monkeypatch, admin_override_requests_ui, [riga], admin_override_requests_ui.override_requests_page)


def test_the_old_qr_search_is_cleared_with_italian_words(monkeypatch):
    testo = apri(monkeypatch, admin_legacy_ui, [], admin_legacy_ui.admin_legacy_pages, "vino")
    assert "Svuota ricerca" in testo and not re.search(r"\breset\b", testo, re.I)


# ---------------------------------------------------------------- documenti


def test_the_live_checklist_names_every_paypal_notice_we_handle():
    testo = (DOCS / "PAYPAL_LIVE_READINESS_2026-10-29.md").read_text(encoding="utf-8")
    assert [nome for nome in admin_paypal_webhooks_ui._EVENTS if f"`{nome}`" not in testo] == []


def test_the_refund_procedure_uses_the_words_of_the_page():
    testo = (DOCS / "PAYMENT_REFUND_DISPUTE_RUNBOOK_2026-10-29.md").read_text(encoding="utf-8")
    titoli = re.findall(r"^### (.+)$", testo.split("## Decisioni consentite nell'admin")[1].split("\n## ")[0], re.M)
    assert titoli == [admin_paypal_webhooks_ui._RESOLUTION_LABELS[nome] for nome in ("resolved_external", "false_positive")]


# ---------------------------------------------------------------- riconciliazione


@pytest.fixture
def riconciliazione():
    """Schema proprio con le sole tabelle lette dallo script, che si collega senza poter scrivere."""
    url = os.getenv("QRFACILE_TEST_DATABASE_URL", "").strip()
    if not url:
        pytest.skip("QRFACILE_TEST_DATABASE_URL is not configured")
    config = conninfo_to_dict(url)
    assert config.get("host") in {"localhost", "127.0.0.1", "::1"} and config.get("dbname", "").startswith("qrfacile_test_")
    nome = f"g12_admin_{os.getpid()}"
    with psycopg.connect(url, autocommit=True, options=f"-c search_path={nome}") as db:
        db.execute(f"CREATE SCHEMA {nome}")
        try:
            db.execute("""
                CREATE TABLE orders (id bigint, user_id bigint, status text, payment_environment text, paypal_capture_id text,
                    paid_at bigint, amount_cents int, currency text);
                CREATE TABLE credit_ledger (user_id bigint, ref_table text, ref_id bigint, credit_type text, delta int);
                CREATE TABLE paypal_webhook_events (event_type text, verification_status text, reviewed_at timestamptz);
            """)
            yield db, make_conninfo(url, options=f"-c search_path={nome} -c default_transaction_read_only=on")
        finally:
            db.execute(f"DROP SCHEMA {nome} CASCADE")


@pytest.mark.integration
@pytest.mark.parametrize("evento, stato, gestito, aperti", [
    ("PAYMENT.CAPTURE.REFUNDED", "manual_review", False, 1),
    ("PAYMENT.CAPTURE.REVERSED", "manual_review", False, 1),
    ("PAYMENT.CAPTURE.REVERSED", "failed", False, 1),
    ("PAYMENT.CAPTURE.REVERSED", "manual_review", True, 0),
    ("PAYMENT.CAPTURE.REVERSED", "ignored", False, 0),
    ("CHECKOUT.PAYMENT-APPROVAL.REVERSED", "manual_review", False, 0),
])
def test_open_cases_include_payments_taken_back_by_paypal(riconciliazione, monkeypatch, capsys, evento, stato, gestito, aperti):
    db, sola_lettura = riconciliazione
    db.execute("INSERT INTO paypal_webhook_events VALUES (%s,%s,CASE WHEN %s THEN now() END)", (evento, stato, gestito))
    monkeypatch.setenv("DATABASE_URL", sola_lettura)
    assert check_payment_reconciliation.main([]) == aperti
    uscita = capsys.readouterr()
    assert f"refund_review_open={aperti}" in uscita.out + uscita.err
    assert ("reasons=refund_review_open " in uscita.err) is bool(aperti)
