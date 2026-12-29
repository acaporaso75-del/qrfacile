"""Ogni commissione resta legata alla sua richiesta di pagamento: migrazione, dati vecchi e dati nuovi."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import psycopg
import pytest
from psycopg import sql
from test_difetti_admin import area, mailbox, outcome, pages  # noqa: F401
from test_g12_commissioni import INVIATA, chiedi, ferme, matura
from test_print_send_and_files import ADMIN, STUDIO

pytestmark = pytest.mark.integration
SQL = Path(__file__).resolve().parents[1] / "sql"
PAGATA, RIFIUTATA = {"msg": "Richiesta segnata come pagata"}, {"msg": "Richiesta rifiutata"}
NON_TORNA = {"err": "Le commissioni di questa richiesta non danno il suo importo: non è cambiato nulla, serve un controllo"}


def esegui(pages, nome="2026_payout_commission_link"):  # noqa: F811
    """Esegue il file e restituisce gli avvisi del database."""
    avvisi = []

    def annota(avviso):
        if avviso.severity_nonlocalized == "WARNING":
            avvisi.append(avviso.message_primary)
    pages.db.add_notice_handler(annota)
    try:
        pages.db.execute((SQL / f"{nome}.sql").read_text(encoding="utf-8"))
    finally:
        pages.db.remove_notice_handler(annota)
        pages.db.execute("ROLLBACK")
    return avvisi


def indietro(pages):  # noqa: F811
    return esegui(pages, "2026_payout_commission_link_rollback")


def colonna(pages):  # noqa: F811
    return pages.db.execute("""SELECT count(*) FROM information_schema.columns WHERE table_schema=current_schema()
        AND table_name='commission_ledger' AND column_name='payout_request_id'""").fetchone()[0] == 1


@pytest.fixture
def vecchi(pages):  # noqa: F811
    """Dati di prima della migrazione: la tabella non ha ancora la colonna."""
    indietro(pages)
    assert not colonna(pages)
    pages.db.execute("""
        INSERT INTO payout_requests(id, studio_user_id, amount_eur, status) VALUES
            (101, 3, 250, 'requested'), (102, 7, 210, 'requested'), (103, 7, 220, 'requested'),
            (104, 8, 300, 'requested'), (105, 3, 400, 'paid'), (106, 3, 230, 'rejected');
        INSERT INTO commission_ledger(studio_user_id, amount_eur, status) VALUES
            (3, 150.50, 'requested'), (3, 99.50, 'requested'), (3, 230, 'available'), (3, 400, 'paid'), (3, 12, 'maturing'),
            (7, 210, 'requested'), (7, 220, 'requested'), (8, 299, 'requested');
    """)
    return pages


def registro(pages):  # noqa: F811
    return pages.db.execute("""SELECT studio_user_id, amount_eur::float, status, payout_request_id
        FROM commission_ledger ORDER BY studio_user_id, amount_eur""").fetchall()


def decidi(pages, numero, azione):  # noqa: F811
    pages.actor.value = ADMIN
    return outcome(pages.client.post(f"/admin/payouts/{numero}/{azione}", data={"note": "nota"}))


def stati(pages):  # noqa: F811
    return dict(pages.db.execute("SELECT id, status FROM payout_requests").fetchall())


COLLEGATI = [
    (3, 12.0, "maturing", None), (3, 99.5, "requested", 101), (3, 150.5, "requested", 101), (3, 230.0, "available", None),
    (3, 400.0, "paid", None), (7, 210.0, "requested", None), (7, 220.0, "requested", None), (8, 299.0, "requested", None)]


def test_old_data_is_linked_only_when_certain(vecchi):
    prima = vecchi.db.execute("SELECT studio_user_id, amount_eur::float, status FROM commission_ledger ORDER BY 1, 2").fetchall()
    for _ in range(2):
        assert esegui(vecchi) == ["Richieste di pagamento da collegare a mano: 102, 103, 104"]
        assert registro(vecchi) == COLLEGATI
    assert [riga[:3] for riga in registro(vecchi)] == prima
    assert vecchi.db.execute("""SELECT count(*) FROM pg_constraint
        WHERE conrelid='commission_ledger'::regclass AND contype='f'""").fetchone() == (1,)


@pytest.mark.parametrize("azione, esito, stato, commissioni, legame", [
    ("mark-paid", PAGATA, "paid", "paid", 101), ("reject", RIFIUTATA, "rejected", "available", None)])
def test_old_request_is_decided_after_the_migration(vecchi, azione, esito, stato, commissioni, legame):
    esegui(vecchi)
    assert decidi(vecchi, 101, azione) == esito
    assert stati(vecchi)[101] == stato
    attese = [(s, i, commissioni, legame) if r == 101 else (s, i, st, r) for s, i, st, r in COLLEGATI]
    assert registro(vecchi) == attese


@pytest.mark.parametrize("azione", ["mark-paid", "reject"])
def test_uncertain_old_request_waits_for_a_check(vecchi, azione):
    esegui(vecchi)
    prima = stati(vecchi)
    for numero in (102, 104):
        assert decidi(vecchi, numero, azione) == NON_TORNA
    assert (stati(vecchi), registro(vecchi)) == (prima, COLLEGATI)
    # Dopo il collegamento a mano la richiesta si chiude, e l'altra dello stesso studio resta com'era.
    vecchi.db.execute("UPDATE commission_ledger SET payout_request_id=102 WHERE studio_user_id=7 AND amount_eur=210")
    assert decidi(vecchi, 102, azione) in (PAGATA, RIFIUTATA)
    assert stati(vecchi)[103] == "requested" and (7, 220.0, "requested", None) in registro(vecchi)
    # Rimasta sola, l'altra si collega rieseguendo la migrazione.
    assert esegui(vecchi) == ["Richieste di pagamento da collegare a mano: 104"]
    assert (7, 220.0, "requested", 103) in registro(vecchi)


def test_running_again_covers_what_the_old_app_did_meanwhile(vecchi):
    esegui(vecchi)
    # La versione precedente rifiuta la 101 senza toccare la colonna, e poi apre la 107.
    vecchi.db.execute("""
        UPDATE payout_requests SET status='rejected' WHERE id=101;
        UPDATE commission_ledger SET status='requested' WHERE studio_user_id=3 AND status IN ('requested','available');
        INSERT INTO payout_requests(id, studio_user_id, amount_eur, status) VALUES (107, 3, 480, 'requested');
    """)
    esegui(vecchi)
    assert [riga for riga in registro(vecchi) if riga[0] == 3 and riga[2] == "requested"] == [
        (3, 99.5, "requested", 107), (3, 150.5, "requested", 107), (3, 230.0, "requested", 107)]


def test_going_back_keeps_amounts_and_states(vecchi):
    esegui(vecchi)
    with pytest.raises(psycopg.errors.RaiseException, match="piu' richieste aperte"):
        indietro(vecchi)
    assert colonna(vecchi) and registro(vecchi) == COLLEGATI
    vecchi.db.execute("UPDATE payout_requests SET status='paid' WHERE id=103")
    for _ in range(2):
        indietro(vecchi)
        assert not colonna(vecchi)
    assert vecchi.db.execute("SELECT studio_user_id, amount_eur::float, status FROM commission_ledger ORDER BY 1, 2").fetchall() == [
        riga[:3] for riga in COLLEGATI]
    esegui(vecchi)
    assert (3, 99.5, "requested", 101) in registro(vecchi)


def test_without_the_tables_nothing_is_left_behind(pages):  # noqa: F811
    pages.db.execute("DROP TABLE commission_ledger")
    with pytest.raises(psycopg.errors.UndefinedTable):
        esegui(pages)
    assert pages.db.execute("SELECT to_regclass('commission_ledger')").fetchone() == (None,)


def due_richieste(pages):  # noqa: F811
    pages.actor.value = STUDIO
    for importo in (250, 300):
        matura(pages, importo)
        assert chiedi(pages) == INVIATA
    numeri = [riga[0] for riga in pages.db.execute("SELECT id FROM payout_requests ORDER BY id").fetchall()]
    assert registro(pages) == [(3, 250.0, "requested", numeri[0]), (3, 300.0, "requested", numeri[1])]
    return numeri


@pytest.mark.parametrize("prima", [0, 1])
def test_each_decision_moves_only_its_own_commissions(pages, prima):  # noqa: F811
    numeri = due_richieste(pages)
    importi = [250.0, 300.0]
    dopo = 1 - prima
    assert decidi(pages, numeri[prima], "reject") == RIFIUTATA
    assert sorted(registro(pages)) == sorted([
        (3, importi[prima], "available", None), (3, importi[dopo], "requested", numeri[dopo])])
    assert decidi(pages, numeri[dopo], "mark-paid") == PAGATA
    assert decidi(pages, numeri[dopo], "reject") == {"err": "Stato non valido"}
    # La commissione rifiutata si puo' chiedere di nuovo, in una richiesta nuova.
    pages.actor.value = STUDIO
    assert chiedi(pages) == INVIATA
    nuova = pages.db.execute("SELECT max(id) FROM payout_requests").fetchone()[0]
    assert nuova not in numeri
    assert sorted(registro(pages)) == sorted([
        (3, importi[prima], "requested", nuova), (3, importi[dopo], "paid", numeri[dopo])])
    assert esegui(pages) == []


def test_two_decisions_together_do_not_touch_each_other(pages, local_test_database_url):  # noqa: F811
    numeri = due_richieste(pages)
    schema = pages.db.execute("SELECT current_schema()").fetchone()[0]
    with ThreadPoolExecutor(max_workers=2) as pool:
        with psycopg.connect(local_test_database_url) as cancello:
            cancello.execute(sql.SQL("LOCK TABLE {}.commission_ledger IN SHARE ROW EXCLUSIVE MODE").format(sql.Identifier(schema)))
            esiti = [pool.submit(decidi, pages, numeri[0], "mark-paid"), pool.submit(decidi, pages, numeri[1], "reject")]
            ferme(pages, 2)
        assert [e.result(timeout=30) for e in esiti] == [PAGATA, RIFIUTATA]
    assert registro(pages) == [(3, 250.0, "paid", numeri[0]), (3, 300.0, "available", None)]
