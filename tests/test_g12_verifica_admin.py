"""Seconda lettura del lavoro sull'amministratore: date lette da PostgreSQL e casi PayPal contati una volta sola."""
from contextlib import nullcontext
from datetime import datetime, timezone
from types import SimpleNamespace

import psycopg
import pytest
from psycopg.rows import dict_row
from test_paypal_webhooks import _headers, _post_webhook, webhook_postgres  # noqa: F401 - fixture condivisa

from qrfacile_app import admin_customer_ui, admin_paypal_webhooks_ui
from qrfacile_app.modules import admin_ui
from scripts import check_payment_reconciliation

UTC = timezone.utc


@pytest.mark.integration
@pytest.mark.parametrize("zona", ["UTC", "Europe/Rome", "America/New_York"])
@pytest.mark.parametrize("istante, letto", [
    (datetime(2026, 3, 29, 0, 59, 59, tzinfo=UTC), "29/03/2026 01:59"),
    (datetime(2026, 3, 29, 1, 0, tzinfo=UTC), "29/03/2026 03:00"),
    (datetime(2026, 10, 25, 0, 30, tzinfo=UTC), "25/10/2026 02:30"),
    (datetime(2026, 10, 25, 1, 30, tzinfo=UTC), "25/10/2026 02:30"),
    (datetime(2026, 12, 31, 23, 0, tzinfo=UTC), "01/01/2027 00:00"),
])
def test_a_date_read_from_the_database_is_italian_in_any_session(local_test_database_url, zona, istante, letto):
    with psycopg.connect(local_test_database_url, options=f"-c timezone={zona}") as db:
        data, secondi = db.execute("SELECT %s::timestamptz, extract(epoch FROM %s::timestamptz)::bigint", (istante, istante)).fetchone()
    for valore in (data, secondi):
        assert admin_ui.readable_time(valore) == admin_customer_ui._fmt_ts(valore) == letto


def test_milliseconds_are_never_shown_as_a_wrong_date():
    # L'app salva secondi: un numero in millisecondi non deve diventare una data inventata.
    millisecondi = 1_782_900_000_000
    assert admin_ui.readable_time(millisecondi) == "-"
    assert admin_customer_ui._fmt_ts(millisecondi) == str(millisecondi)


def aperti(conn):
    """Conta con lo script vero sulla stessa connessione della prova."""
    conn.commit()
    lettura = SimpleNamespace(cursor=lambda: conn.cursor(row_factory=dict_row))
    with pytest.MonkeyPatch.context() as cambio:
        cambio.setattr(check_payment_reconciliation.psycopg, "connect", lambda *a, **k: nullcontext(lettura))
        return check_payment_reconciliation.query_reconciliation("finto", connect_timeout=1)["refund_review_open"]


@pytest.mark.integration
def test_each_paypal_notice_counts_once_until_it_is_handled(webhook_postgres, monkeypatch):  # noqa: F811
    conn = webhook_postgres

    def avviso(numero, tipo):
        _post_webhook({"id": numero, "event_type": tipo, "resource": {"id": "CAP-1"}}, _headers())

    assert aperti(conn) == 0
    avviso("WH-1", "PAYMENT.CAPTURE.REVERSED")
    avviso("WH-1", "PAYMENT.CAPTURE.REVERSED")
    assert aperti(conn) == 1
    avviso("WH-2", "PAYMENT.CAPTURE.REFUNDED")
    assert aperti(conn) == 2
    for numero, tipo in (("WH-3", "PAYMENT.CAPTURE.PENDING"), ("WH-4", "PAYMENT.CAPTURE.DENIED"),
                         ("WH-5", "CHECKOUT.PAYMENT-APPROVAL.REVERSED"), ("WH-6", "CUSTOMER.DISPUTE.CREATED")):
        avviso(numero, tipo)
    assert aperti(conn) == 2

    monkeypatch.setattr(admin_paypal_webhooks_ui, "pg", lambda: nullcontext(conn))
    monkeypatch.setattr(admin_paypal_webhooks_ui, "require_csrf_or_same_origin", lambda request: None)
    monkeypatch.setattr(admin_paypal_webhooks_ui, "require_any_role", lambda *a: {"id": 1, "role": "admin"})
    numero = conn.execute("SELECT id FROM paypal_webhook_events WHERE event_id='WH-1'").fetchone()[0]
    admin_paypal_webhooks_ui.review_paypal_webhook(SimpleNamespace(), numero, "resolved_external", "Verificato")
    assert aperti(conn) == 1
