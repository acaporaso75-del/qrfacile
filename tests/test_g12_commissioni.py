"""Pagamenti agli studi: importi all'italiana e richieste che non contano due volte le stesse commissioni."""
from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor

import psycopg
import pytest
from psycopg import sql
from test_difetti_admin import area, mailbox, outcome, pages, words  # noqa: F401
from test_g9_testi import fake_pg
from test_print_send_and_files import ADMIN, STUDIO

from qrfacile_app import admin_payouts_ui

INVIATA, SOTTO = {"msg": "Richiesta inviata"}, {"err": "Soglia non raggiunta"}


@pytest.mark.parametrize("importo, scritto", [(250, "250,00€"), (1234.5, "1.234,50€"), (None, "0,00€")])
def test_admin_reads_amounts_the_italian_way(monkeypatch, importo, scritto):
    riga = {"id": 5, "studio_user_id": 3, "amount_eur": importo, "status": "requested", "studio_email": "s@example.test"}
    monkeypatch.setattr(admin_payouts_ui, "pg", fake_pg([riga]))
    monkeypatch.setattr(admin_payouts_ui, "_balances", lambda *a: {"wine": 1, "generic": 1})
    monkeypatch.setattr(admin_payouts_ui, "require_any_role", lambda *a: {"id": 1, "role": "admin", "email": "a@example.test"})
    monkeypatch.setattr(admin_payouts_ui, "page", lambda **parti: parti["body_html"])
    assert f"Importo {scritto} IBAN" in words(admin_payouts_ui.admin_payouts(None).body.decode())


def matura(pages, importo):  # noqa: F811
    pages.db.execute("INSERT INTO commission_ledger (studio_user_id, amount_eur, status) VALUES (3,%s,'available')", (importo,))


def chiedi(pages):  # noqa: F811
    return outcome(pages.client.post("/studio/request-payout", data={"iban": "IBAN-DI-PROVA", "beneficiary": "Studio"}))


def richieste(pages):  # noqa: F811
    return [(float(importo), stato) for importo, stato in
            pages.db.execute("SELECT amount_eur, status FROM payout_requests ORDER BY id").fetchall()]


def ferme(pages, quante):  # noqa: F811
    """Aspetta che l'app abbia davvero quante richieste ferme su un blocco del database."""
    scadenza = time.monotonic() + 15
    while time.monotonic() < scadenza:
        if pages.db.execute("""SELECT count(*) FROM pg_stat_activity
                WHERE datname=current_database() AND wait_event_type='Lock'""").fetchone()[0] == quante:
            return
        time.sleep(0.05)
    raise AssertionError(f"attese {quante} richieste ferme sul database")


@pytest.mark.integration
def test_new_commissions_can_be_requested_while_the_first_request_waits(pages):  # noqa: F811
    pages.actor.value = STUDIO
    matura(pages, 250)
    assert [chiedi(pages), chiedi(pages)] == [INVIATA, SOTTO]
    matura(pages, 199.99)
    assert chiedi(pages) == SOTTO
    matura(pages, 100.01)
    assert chiedi(pages) == INVIATA
    assert richieste(pages) == [(250.0, "requested"), (300.0, "requested")]
    pages.actor.value = ADMIN
    elenco = words(pages.client.get("/admin/payouts").text)
    assert "Importo 250,00€ IBAN" in elenco and "Importo 300,00€ IBAN" in elenco


@pytest.mark.integration
def test_requests_sent_together_never_share_a_commission(pages, local_test_database_url):  # noqa: F811
    pages.actor.value = STUDIO
    matura(pages, 250)
    schema = pages.db.execute("SELECT current_schema()").fetchone()[0]
    with ThreadPoolExecutor(max_workers=2) as pool:
        # La terza connessione tiene ferme le due richieste mentre maturano altre commissioni: la prima che riparte
        # le prende tutte, l'altra non trova piu' nulla.
        with psycopg.connect(local_test_database_url) as gate:
            gate.execute(sql.SQL("LOCK TABLE {}.payout_requests IN SHARE ROW EXCLUSIVE MODE").format(sql.Identifier(schema)))
            prima = pool.submit(chiedi, pages)
            ferme(pages, 1)
            matura(pages, 300)
            seconda = pool.submit(chiedi, pages)
            ferme(pages, 2)
        assert sorted([prima.result(timeout=30), seconda.result(timeout=30)], key=str) == [SOTTO, INVIATA]
    assert richieste(pages) == [(550.0, "requested")]
    assert pages.db.execute("SELECT sum(amount_eur), count(*) FROM commission_ledger WHERE status='requested'").fetchone() == (550, 2)
