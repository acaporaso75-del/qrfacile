"""Verifica indipendente del legame fra commissioni e richieste di pagamento: storie casuali, due versioni, blocchi."""
from __future__ import annotations

import random
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from itertools import combinations
from pathlib import Path
from types import ModuleType, SimpleNamespace

import psycopg
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from psycopg import sql
from test_difetti_admin import area, mailbox, outcome, pages  # noqa: F401
from test_g12_commissioni import INVIATA, SOTTO, ferme
from test_g12_commissioni_legame import NON_TORNA, PAGATA, RIFIUTATA, colonna, esegui, indietro

from qrfacile_app import auth_core

pytestmark = pytest.mark.integration
RADICE = Path(__file__).resolve().parents[1]
MIGRAZIONE = (RADICE / "sql" / "2026_payout_commission_link.sql").read_text(encoding="utf-8")
PRECEDENTE = "6da3a42"  # l'ultima versione dell'app senza la colonna
CHIUSA = {"err": "Stato non valido"}
ESITI = {"mark-paid": PAGATA, "reject": RIFIUTATA}


def misura(testo):
    """Si legge nel registro della CI anche quando la prova riesce."""
    with cattura.global_and_fixture_disabled():
        print(f"\nMISURA {testo}", flush=True)


@pytest.fixture(autouse=True, scope="module")
def registro_della_ci(pytestconfig):
    global cattura
    cattura = pytestconfig.pluginmanager.getplugin("capturemanager")


def versione_precedente(nome):
    codice = subprocess.run(["git", "show", f"{PRECEDENTE}:qrfacile_app/{nome}.py"], cwd=RADICE, check=True,
                            capture_output=True).stdout.decode("utf-8")
    assert "payout_request_id" not in codice
    modulo = ModuleType(f"precedente_{nome}")
    exec(compile(codice, f"precedente_{nome}.py", "exec"), modulo.__dict__)
    return modulo


@pytest.fixture
def banco(pages, monkeypatch, local_test_database_url):  # noqa: F811
    """Le due versioni dell'app sullo stesso database; chi agisce e' scritto in ogni richiesta, cosi' si puo' agire insieme."""
    monkeypatch.setattr(auth_core, "get_current_user", lambda request: {
        "id": int(request.headers["x-prova-id"]), "role": request.headers["x-prova-ruolo"], "email": "prova@example.invalid"})
    pages.db.execute("ALTER TABLE commission_ledger ADD COLUMN id bigserial PRIMARY KEY")
    schema = pages.db.execute("SELECT current_schema()").fetchone()[0]
    vecchia = FastAPI()
    for nome in ("studio_payout_ui", "admin_payouts_ui"):
        vecchia.include_router(versione_precedente(nome).router)

    def connessione(**opzioni):
        c = psycopg.connect(local_test_database_url, **opzioni)
        c.execute(sql.SQL("SET search_path TO {}").format(sql.Identifier(schema)))
        c.commit()
        return c

    with TestClient(vecchia, follow_redirects=False, headers=dict(pages.client.headers)) as prima:
        yield SimpleNamespace(pages=pages, db=pages.db, nuova=pages.client, vecchia=prima, connessione=connessione)


def chiedi(app, studio=3):
    return outcome(app.post("/studio/request-payout", data={"iban": "IBAN-DI-PROVA", "beneficiary": "Studio"},
                            headers={"x-prova-id": str(studio), "x-prova-ruolo": "studio"}))


def decidi(app, numero, azione):
    return outcome(app.post(f"/admin/payouts/{numero}/{azione}", data={"note": "nota"},
                            headers={"x-prova-id": "5", "x-prova-ruolo": "admin"}))


def matura(b, importo, studio=3, stato="available"):
    return b.db.execute("INSERT INTO commission_ledger (studio_user_id, amount_eur, status) VALUES (%s,%s,%s) RETURNING id",
                        (studio, importo, stato)).fetchone()[0]


def commissioni(b):
    return {r[0]: tuple(r[1:]) for r in b.db.execute(
        "SELECT id, studio_user_id, amount_eur, status, payout_request_id FROM commission_ledger").fetchall()}


def richieste(b):
    return {r[0]: tuple(r[1:]) for r in b.db.execute(
        "SELECT id, studio_user_id, amount_eur, status FROM payout_requests").fetchall()}


def conti_a_posto(b):
    """Ogni richiesta aperta o pagata contiene esattamente il suo importo; nient'altro e' legato, richiesto o pagato."""
    voci, tutte = commissioni(b), richieste(b)
    for numero, (studio, importo, stato) in tutte.items():
        sue = [v for v in voci.values() if v[3] == numero]
        assert all(v[0] == studio and v[2] == stato for v in sue)
        assert sum(v[1] for v in sue) == (0 if stato == "rejected" else importo)
    assert all((v[3] is not None) == (v[2] in ("requested", "paid")) for v in voci.values())


def importo_a_caso(caso):
    return Decimal(caso.randint(1, 26000)) / 100


@pytest.mark.parametrize("seme", range(10))
def test_random_stories_match_a_simple_model(banco, seme):
    caso, voci, attese = random.Random(seme), {}, {}
    for _ in range(45):
        mossa, studio = caso.choice(["matura", "matura", "chiedi", "chiedi", "decidi", "decidi", "migra"]), caso.choice([3, 7])
        if mossa == "matura":
            importo = importo_a_caso(caso)
            voci[matura(banco, importo, studio)] = (studio, importo, "available", None)
        elif mossa == "chiedi":
            pronte = [n for n, v in voci.items() if v[0] == studio and v[2] == "available"]
            totale = sum(voci[n][1] for n in pronte)
            esito = chiedi(banco.nuova, studio)
            assert esito == (INVIATA if totale >= 200 else SOTTO)
            if esito == INVIATA:
                numero = max(richieste(banco))
                assert numero not in attese
                attese[numero] = (studio, totale, "requested")
                voci.update({n: (studio, voci[n][1], "requested", numero) for n in pronte})
        elif mossa == "decidi" and attese:
            numero, azione = caso.choice(sorted(attese)), caso.choice(sorted(ESITI))
            aperta = attese[numero][2] == "requested"
            assert decidi(banco.nuova, numero, azione) == (ESITI[azione] if aperta else CHIUSA)
            if aperta:
                pagata = azione == "mark-paid"
                attese[numero] = (*attese[numero][:2], "paid" if pagata else "rejected")
                voci.update({n: (*v[:2], "paid", numero) if pagata else (*v[:2], "available", None)
                             for n, v in voci.items() if v[3] == numero})
        elif mossa == "migra":
            assert esegui(banco.pages) == []
        assert (commissioni(banco), richieste(banco)) == (voci, attese)
    conti_a_posto(banco)


@pytest.mark.parametrize("seme", range(3))
def test_everything_at_the_same_time_keeps_the_accounts(banco, seme):
    fine, errori = time.monotonic() + 5, []
    fatte = dict.fromkeys(("inviate", "decise", "migrazioni"), 0)
    serratura = threading.Lock()

    def lavora(parte, numero):
        caso = random.Random(f"{seme}-{parte}-{numero}")
        try:
            with banco.connessione(autocommit=True) as mia:
                while time.monotonic() < fine:
                    riuscite = 0
                    if parte == "inviate":
                        mia.execute("INSERT INTO commission_ledger (studio_user_id, amount_eur, status) VALUES (3,%s,'available')",
                                    (importo_a_caso(caso),))
                        riuscite = chiedi(banco.nuova) == INVIATA
                    elif parte == "decise":
                        aperte = mia.execute("SELECT id FROM payout_requests WHERE status='requested' ORDER BY id LIMIT 2").fetchall()
                        if aperte:
                            esito = decidi(banco.nuova, caso.choice(aperte)[0], caso.choice(sorted(ESITI)))
                            assert esito in (PAGATA, RIFIUTATA, CHIUSA), esito
                            riuscite = esito != CHIUSA
                    else:
                        mia.execute(MIGRAZIONE)
                        riuscite = 1
                        time.sleep(0.2)
                    with serratura:
                        fatte[parte] += riuscite
        except Exception as errore:  # riportato sotto: un errore in un filo non deve passare inosservato
            errori.append(repr(errore))
    with ThreadPoolExecutor(max_workers=8) as pool:
        for parte, quanti in (("inviate", 4), ("decise", 3), ("migrazioni", 1)):
            for numero in range(quanti):
                pool.submit(lavora, parte, numero)
    assert errori == []
    assert min(fatte.values()) > 0
    misura(f"insieme: {fatte}")
    conti_a_posto(banco)


@pytest.mark.parametrize("azioni", [("mark-paid", "reject"), ("reject", "mark-paid"), ("mark-paid", "mark-paid")])
def test_only_one_decision_wins_on_the_same_request(banco, azioni):
    matura(banco, 250)
    assert chiedi(banco.nuova) == INVIATA
    numero = max(richieste(banco))
    with ThreadPoolExecutor(max_workers=2) as pool:
        with banco.connessione() as cancello:
            cancello.execute("SELECT 1 FROM payout_requests WHERE id=%s FOR UPDATE", (numero,))
            esiti = [pool.submit(decidi, banco.nuova, numero, azione) for azione in azioni]
            ferme(banco.pages, 2)
        esiti = [e.result(timeout=30) for e in esiti]
    assert sorted(e == CHIUSA for e in esiti) == [False, True]
    vinta = next(a for a, e in zip(azioni, esiti) if e != CHIUSA)
    assert esiti[azioni.index(vinta) if azioni[0] != azioni[1] else esiti.index(PAGATA)] == ESITI[vinta]
    assert richieste(banco)[numero][2] == ("paid" if vinta == "mark-paid" else "rejected")
    conti_a_posto(banco)


# ---------------------------------------------------------------- due versioni dell'app

def passi_precedenti(b, caso, quanti, una_alla_volta):
    """La versione precedente lavora per un po'."""
    for _ in range(quanti):
        aperte = [n for n, r in richieste(b).items() if r[2] == "requested"]
        if caso.random() < 0.6 or not aperte:
            matura(b, importo_a_caso(caso))
            if not (una_alla_volta and aperte):
                chiedi(b.vecchia)
        else:
            numero, azione = caso.choice(aperte), caso.choice(sorted(ESITI))
            assert decidi(b.vecchia, numero, azione) == ESITI[azione]


@pytest.mark.parametrize("una_alla_volta", [True, False])
def test_from_one_version_to_the_other(banco, una_alla_volta):
    ferme_ora = collegabili = totali = 0
    for seme in range(30):
        banco.db.execute("TRUNCATE commission_ledger, payout_requests")
        indietro(banco.pages)
        caso = random.Random(seme)
        # Prima, fra la migrazione e il rilascio, poi la nuova versione con la migrazione rieseguita.
        for _ in range(2):
            passi_precedenti(banco, caso, 9, una_alla_volta)
            prima = {n: v[:3] for n, v in (commissioni(banco) if colonna(banco.pages) else {
                r[0]: r[1:] for r in banco.db.execute("SELECT id, studio_user_id, amount_eur, status FROM commission_ledger")}).items()}
            stato_richieste = richieste(banco)
            avvisi = esegui(banco.pages)
            assert {n: v[:3] for n, v in commissioni(banco).items()} == prima and richieste(banco) == stato_richieste
            legami = commissioni(banco)
            assert esegui(banco.pages) == avvisi and commissioni(banco) == legami
            assert not (una_alla_volta and avvisi)
        aperte = [n for n, r in richieste(banco).items() if r[2] == "requested"]
        caso.shuffle(aperte)
        gia_pagate, pagati = sum(v[1] for v in commissioni(banco).values() if v[2] == "paid"), Decimal(0)
        for numero in aperte:
            voci, azione = commissioni(banco), caso.choice(sorted(ESITI))
            sue = {n for n, v in voci.items() if v[3] == numero and v[2] == "requested"}
            torna = sum(voci[n][1] for n in sue) == richieste(banco)[numero][1]
            totali += 1
            ferme_ora += not torna
            if not torna:
                libere = [v[1] for v in voci.values() if v[2] == "requested" and v[3] is None]
                collegabili += any(sum(g) == richieste(banco)[numero][1] for k in range(1, len(libere) + 1) for g in combinations(libere, k))
            assert decidi(banco.nuova, numero, azione) == (ESITI[azione] if torna else NON_TORNA)
            dopo = commissioni(banco)
            assert {n for n in voci if voci[n] != dopo[n]} == (sue if torna else set())
            assert torna or not (avvisi == [])
            pagati += richieste(banco)[numero][1] if torna and azione == "mark-paid" else 0
        assert gia_pagate + pagati == sum(v[1] for v in commissioni(banco).values() if v[2] == "paid")
    assert totali and not (una_alla_volta and ferme_ora)
    misura(f"una alla volta={una_alla_volta}: {totali} richieste aperte, {ferme_ora} ferme, {collegabili} con commissioni libere che danno il loro importo")


def test_previous_version_works_with_the_column_and_after_the_rollback(banco):
    for passo in range(2):
        matura(banco, 250)
        assert chiedi(banco.vecchia) == INVIATA
        assert decidi(banco.vecchia, max(richieste(banco)), "mark-paid") == PAGATA
        assert {r[2] for r in richieste(banco).values()} == {"paid"}
        if passo == 0:
            indietro(banco.pages)
            assert not colonna(banco.pages)
    assert esegui(banco.pages) == []


def test_new_version_before_the_migration_changes_nothing(banco):
    indietro(banco.pages)
    matura(banco, 250)
    banco.db.execute("INSERT INTO payout_requests(id, studio_user_id, amount_eur, status) VALUES (900, 7, 300, 'requested')")
    prima = richieste(banco)
    for azione in (lambda: chiedi(banco.nuova), lambda: decidi(banco.nuova, 900, "mark-paid"), lambda: decidi(banco.nuova, 900, "reject")):
        with pytest.raises(psycopg.errors.UndefinedColumn):
            azione()
    assert richieste(banco) == prima
    assert banco.db.execute("SELECT status FROM commission_ledger").fetchall() == [("available",)]
    # Leggere resta possibile.
    assert banco.nuova.get("/admin/payouts", headers={"x-prova-id": "5", "x-prova-ruolo": "admin"}).status_code == 200


def test_open_request_without_commissions_cannot_be_closed_from_the_page(banco):
    banco.db.execute("INSERT INTO payout_requests(id, studio_user_id, amount_eur, status) VALUES (900, 3, 250, 'requested')")
    for azione in ESITI:
        assert decidi(banco.nuova, 900, azione) == NON_TORNA
    assert esegui(banco.pages) == ["Richieste di pagamento da collegare a mano: 900"]
    # L'elenco dell'amministratore non la distingue dalle altre: lo si scopre solo premendo.
    elenco = banco.nuova.get("/admin/payouts", headers={"x-prova-id": "5", "x-prova-ruolo": "admin"}).text
    assert "Richiesta n. 900" in elenco and "serve un controllo" not in elenco


# ---------------------------------------------------------------- centesimi

@pytest.mark.parametrize("tipo_commissione", ["numeric", "numeric(12,4)", "double precision"])
@pytest.mark.parametrize("tipo_richiesta", ["numeric", "numeric(10,2)"])
def test_fractions_of_a_cent(banco, tipo_commissione, tipo_richiesta):
    banco.db.execute(f"ALTER TABLE commission_ledger ALTER COLUMN amount_eur TYPE {tipo_commissione}")
    banco.db.execute(f"ALTER TABLE payout_requests ALTER COLUMN amount_eur TYPE {tipo_richiesta}")
    respinte = []
    for millesimi in range(200_000, 200_100, 5):
        matura(banco, Decimal(millesimi - 100_000) / 1000)
        matura(banco, 100)
        assert chiedi(banco.nuova) == INVIATA
        assert esegui(banco.pages) == []  # per la migrazione i conti tornano
        numero = max(richieste(banco))
        if decidi(banco.nuova, numero, "mark-paid") != PAGATA:
            respinte.append(millesimi / 1000)
            banco.db.execute("DELETE FROM commission_ledger WHERE payout_request_id=%s", (numero,))
            banco.db.execute("DELETE FROM payout_requests WHERE id=%s", (numero,))
    assert respinte == [], f"{tipo_commissione} / {tipo_richiesta}: richieste che l'app non chiude"


# ---------------------------------------------------------------- blocchi e durata

def migra_altrove(b):
    inizio = time.monotonic()
    with b.connessione(autocommit=True) as c:
        try:
            c.execute(MIGRAZIONE)
            esito = None
        except psycopg.Error as errore:
            esito = type(errore).__name__
    return esito, time.monotonic() - inizio


def test_an_open_reader_stops_the_first_run_but_not_the_second(banco):
    indietro(banco.pages)
    matura(banco, 250)
    with ThreadPoolExecutor(max_workers=2) as pool:
        with banco.connessione() as lettore:
            lettore.execute("SELECT count(*) FROM commission_ledger")
            migrazione = pool.submit(migra_altrove, banco)
            ferme(banco.pages, 1)
            inizio = time.monotonic()
            pagina = banco.nuova.get("/studio/commissions", headers={"x-prova-id": "3", "x-prova-ruolo": "studio"})
            attesa = time.monotonic() - inizio
            esito, durata = migrazione.result(timeout=60)
    misura(f"migrazione ferma: {esito} dopo {durata:.1f} s; pagina dello studio in attesa {attesa:.1f} s")
    assert esito == "LockNotAvailable" and 9 < durata < 15
    assert pagina.status_code == 200 and attesa < 15
    assert not colonna(banco.pages)
    assert esegui(banco.pages) == []
    with banco.connessione() as lettore:
        lettore.execute("SELECT count(*) FROM commission_ledger")
        esito, durata = migra_altrove(banco)
    assert esito is None and durata < 5


def test_a_request_in_progress_and_the_first_run_never_lose_money(banco):
    """La versione precedente tocca le due tabelle nell'ordine opposto alla migrazione."""
    indietro(banco.pages)
    matura(banco, 250)
    with ThreadPoolExecutor(max_workers=1) as pool:
        with banco.connessione() as studio:
            studio.execute("UPDATE commission_ledger SET status='requested' WHERE studio_user_id=3 AND status='available'")
            migrazione = pool.submit(migra_altrove, banco)
            ferme(banco.pages, 1)
            try:
                studio.execute("INSERT INTO payout_requests (studio_user_id, amount_eur, status) VALUES (3,250,'requested')")
                studio.commit()
                inviata = True
            except psycopg.errors.DeadlockDetected:
                studio.rollback()
                inviata = False
        esito, _ = migrazione.result(timeout=60)
    misura(f"incrocio con una richiesta in corso: migrazione {esito or 'riuscita'}, richiesta inviata={inviata}")
    assert (esito, inviata) in (("DeadlockDetected", True), (None, False))
    assert colonna(banco.pages) is (esito is None)
    assert esegui(banco.pages) == []
    conti_a_posto(banco)


def test_time_with_many_rows(banco):
    indietro(banco.pages)
    banco.db.execute("""
        INSERT INTO payout_requests(id, studio_user_id, amount_eur, status)
            SELECT n, 1000 + n % 2000, 1000, CASE WHEN n <= 2000 THEN 'requested' ELSE 'paid' END FROM generate_series(1, 20000) n;
        INSERT INTO commission_ledger(studio_user_id, amount_eur, status)
            SELECT 1000 + n % 2000, 10, CASE WHEN n <= 200000 THEN 'requested' ELSE 'paid' END FROM generate_series(1, 400000) n;
    """)
    tempi = []
    for _ in range(2):
        esito, durata = migra_altrove(banco)
        assert esito is None
        tempi.append(round(durata, 2))
    misura(f"400.000 commissioni e 20.000 richieste: {tempi} s")
    assert banco.db.execute("SELECT count(*) FROM commission_ledger WHERE payout_request_id IS NOT NULL").fetchone() == (200000,)
    assert max(tempi) < 60
