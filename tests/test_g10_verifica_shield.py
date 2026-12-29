"""Verifica indipendente di Shield e degli incassi: approvazioni insieme, secondo fattore, testi veri rispetto ai conti."""
import os
import re
import secrets
import sqlite3
import stat
import time
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace

import psycopg
import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from passlib.totp import TOTP, TokenError
from psycopg import errors
from starlette.exceptions import HTTPException as StarletteHTTPException
from test_g4_accesso_vino_nuovo import mondo  # noqa: F401 - e' una fixture condivisa
from test_g5_admin_cantina import conta
from test_g7_permessi_creazione import Richiesta, altra  # noqa: F401 - altra e' una fixture condivisa
from test_g9_stalli import approva, in_due  # noqa: F401 - approva e' una fixture condivisa
from test_g9_testi import words

from qrfacile_app import admin_otp, error_pages
from qrfacile_app.csrf_core import csrf_token_for_request
from qrfacile_app.db import pg
from qrfacile_app.shield import admin as pannello
from qrfacile_app.shield import events
from qrfacile_app.shield import wine as shield

# ---------------------------------------------------------------- approvazioni insieme


@pytest.fixture
def quarto(monkeypatch):
    """Il registro raggruppa gli eventi uguali per quarto d'ora: qui l'ora la decide la prova."""
    ora = SimpleNamespace(valore=1_800_000_000)
    monkeypatch.setattr(events, "time", SimpleNamespace(time=lambda: ora.valore))
    return ora


def approva_come(approva, admin):  # noqa: F811
    with pg() as db:
        db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
        return shield.approve(db, approva.vino["slug"], admin["id"], "impronta")


def ripetizioni(mondo):  # noqa: F811
    return sorted(r["repeats"] for r in mondo.db.execute("SELECT repeats FROM shield_events").fetchall())


def nessuna_a_meta(mondo):  # noqa: F811
    return mondo.uno("""SELECT count(*) FROM pg_stat_activity WHERE datname=current_database()
                        AND pid<>pg_backend_pid() AND state LIKE 'idle in transaction%%'""") == 0


def insieme(mondo, altra, azioni):  # noqa: F811
    """Le richieste partono, si fermano tutte dietro alla cantina e poi ripartono."""
    altra.execute("SELECT 1 FROM wineries WHERE id=%s FOR UPDATE", (mondo.mia["id"],))
    richieste = [Richiesta(a) for a in azioni]
    in_due(mondo)
    altra.rollback()
    for r in richieste:
        r.join(30)
        assert not r.is_alive()
    return richieste


@pytest.mark.integration
def test_two_different_admins_are_both_recorded(mondo, altra, approva, quarto):  # noqa: F811
    persone = [mondo.persona("admin"), mondo.persona("admin")]
    richieste = insieme(mondo, altra, [lambda p=p: approva_come(approva, p) for p in persone])
    assert [r.errore for r in richieste] == [None, None]
    assert conta(mondo, "shield_wine_labels") == 2 and ripetizioni(mondo) == [1, 1]
    assert {r["actor"] for r in mondo.db.execute("SELECT actor FROM shield_events").fetchall()} == {p["id"] for p in persone}


@pytest.mark.integration
@pytest.mark.parametrize("marta", ["0", "1"], ids=["senza-coda", "con-coda"])
def test_versions_and_events_stay_equal_after_every_collision(mondo, altra, approva, quarto, monkeypatch, marta):  # noqa: F811
    monkeypatch.setenv("SHIELD_MARTA_ENABLED", marta)
    assert approva()  # un evento dello stesso quarto d'ora esiste già
    for giro in (2, 3):
        richieste = insieme(mondo, altra, [approva, approva])
        (rifiuto,) = [r.errore for r in richieste if r.errore]
        assert isinstance(rifiuto, HTTPException) and rifiuto.status_code == 409, repr(rifiuto)
        assert conta(mondo, "shield_wine_labels") == giro and ripetizioni(mondo) == [giro]
        assert conta(mondo, "shield_outbox") == int(marta) and nessuna_a_meta(mondo)
    quarto.valore += 900
    assert approva() and ripetizioni(mondo) == [1, 3]


@pytest.mark.integration
def test_an_event_closed_meanwhile_leaves_everything_as_it_was(mondo, approva, quarto, monkeypatch):  # noqa: F811
    assert approva()
    pronto = shield.candidate

    def poi_chiuso(*valori):
        esito = pronto(*valori)
        mondo.db.execute("UPDATE shield_events SET closed_at=now(),closed_by=1")
        return esito

    monkeypatch.setattr(shield, "candidate", poi_chiuso)
    with pytest.raises(HTTPException) as rifiuto:
        approva()
    assert rifiuto.value.status_code == 409
    assert conta(mondo, "shield_wine_labels") == 1 and ripetizioni(mondo) == [1]
    assert mondo.uno("SELECT count(*) FROM shield_events WHERE closed_at IS NOT NULL") == 1 and nessuna_a_meta(mondo)


@pytest.mark.integration
@pytest.mark.parametrize("guasto", [errors.DeadlockDetected, errors.UniqueViolation, errors.LockNotAvailable,
                                    psycopg.OperationalError, KeyError])
def test_any_other_failure_is_not_disguised(mondo, approva, monkeypatch, guasto):  # noqa: F811
    def rotto(*_a, **_k):
        raise guasto("guasto di prova")

    monkeypatch.setattr(shield, "emit", rotto)
    with pytest.raises(guasto):
        approva()
    assert conta(mondo, "shield_wine_labels") == 0 and nessuna_a_meta(mondo)


@pytest.mark.integration
def test_a_real_database_error_in_the_register_is_not_disguised(mondo, approva):  # noqa: F811
    mondo.db.execute("ALTER TABLE shield_events ADD CONSTRAINT di_prova CHECK (reason<>'WINE_APPROVED')")
    with pytest.raises(errors.CheckViolation):
        approva()
    assert conta(mondo, "shield_wine_labels") == 0 and nessuna_a_meta(mondo)


# ---------------------------------------------------------------- secondo fattore: prima e dopo


def accept_di_prima(uid, code):
    """Copia fedele di accept() su 9bc77e3: serve solo al confronto."""
    if not isinstance(code, str) or not code.isascii() or not code.isdigit() or len(code) != 6:
        return False
    try:
        secret = Path(os.environ["QRFACILE_ADMIN_OTP_DIR"]) / (str(int(uid)) + ".key")
        if secret.is_symlink() or secret.stat().st_mode & (stat.S_IWGRP | stat.S_IRWXO):
            return False
        counter = TOTP(secret.read_text(encoding="ascii").strip()).match(code, window=30).counter
        state = Path(os.environ["QRFACILE_ADMIN_OTP_STATE"])
        if not state.is_absolute():
            return False
        with closing(sqlite3.connect(state, timeout=2)) as db, db:
            db.execute("CREATE TABLE IF NOT EXISTS counters (uid INTEGER PRIMARY KEY, last INTEGER NOT NULL)")
            return db.execute(
                "INSERT INTO counters VALUES (?,?) ON CONFLICT(uid) DO UPDATE SET last=excluded.last "
                "WHERE excluded.last>counters.last", (int(uid), counter)
            ).rowcount == 1
    except (TokenError, ValueError, KeyError, OSError, sqlite3.Error):
        return False


@pytest.fixture
def fattore(monkeypatch, tmp_path):
    if os.name != "posix" or os.geteuid() == 0:
        pytest.skip("servono i permessi POSIX dei file e un utente normale")
    totp, chiave = TOTP.new(), tmp_path / "9.key"
    chiave.write_text(totp.base32_key, encoding="ascii")
    chiave.chmod(0o600)
    monkeypatch.setenv("QRFACILE_ADMIN_OTP_DIR", str(tmp_path))
    monkeypatch.setenv("QRFACILE_ADMIN_OTP_STATE", str(tmp_path / "contatori"))
    return SimpleNamespace(totp=totp, chiave=chiave, cartella=tmp_path, stato=tmp_path / "contatori",
                           codice=lambda **k: totp.generate(**k).token)


def esito(funzione, *valori):
    """True, False oppure 'errore': prima una chiave vuota faceva fallire la richiesta, senza mai farla passare."""
    try:
        return funzione(*valori)
    except TypeError:
        return "errore"


def rinomina(f):
    f.chiave.rename(f.cartella / "vera")
    f.chiave.symlink_to(f.cartella / "vera")


CHIAVI = {
    "buona": (lambda f: None, True),
    "con-a-capo": (lambda f: f.chiave.write_text(f"\n {f.totp.base32_key}\r\n"), True),
    "leggibile-dal-gruppo": (lambda f: f.chiave.chmod(0o640), True),
    "scrivibile-dal-gruppo": (lambda f: f.chiave.chmod(0o620), False),
    "leggibile-da-altri": (lambda f: f.chiave.chmod(0o604), False),
    "scrivibile-da-altri": (lambda f: f.chiave.chmod(0o602), False),
    "senza-permessi": (lambda f: f.chiave.chmod(0), False),
    "vuota": (lambda f: f.chiave.write_text(""), False),
    "solo-spazi": (lambda f: f.chiave.write_text(" \r\n\t"), False),
    "non-ascii": (lambda f: f.chiave.write_bytes(b"\xff\xfe\x00"), False),
    "non-base32": (lambda f: f.chiave.write_text("0189!"), False),
    "di-un-altro": (lambda f: f.chiave.write_text(TOTP.new().base32_key), False),
    "collegamento": (rinomina, False),
    "cartella": (lambda f: (f.chiave.unlink(), f.chiave.mkdir(0o700)), False),
    "assente": (lambda f: f.chiave.unlink(), False),
}


@pytest.mark.parametrize("prepara, passa", CHIAVI.values(), ids=CHIAVI)
def test_the_key_file_opens_exactly_what_it_opened_before(fattore, monkeypatch, prepara, passa):
    codice = fattore.codice()
    prepara(fattore)
    monkeypatch.setenv("QRFACILE_ADMIN_OTP_STATE", str(fattore.cartella / "contatori-di-prima"))
    prima = esito(accept_di_prima, 9, codice)
    monkeypatch.setenv("QRFACILE_ADMIN_OTP_STATE", str(fattore.stato))
    dopo = esito(admin_otp.accept, 9, codice)
    assert dopo is passa and (prima is passa or prima == "errore")
    assert admin_otp.accept(9, codice) is False  # riusato, oppure mai valido


@pytest.mark.parametrize("codice", ["", "12345", "1234567", " 12345", "12345\n", "１２３４５６", "-12345", "abcdef", None, 123456, b"123456"])
def test_a_malformed_code_never_passes(fattore, codice):
    assert admin_otp.accept(9, codice) is False and not fattore.stato.exists()


def test_old_and_replayed_codes_stay_refused(fattore):
    adesso = int(time.time())
    assert admin_otp.accept(9, fattore.codice(time=adesso - 600)) is False
    buono = fattore.codice(time=adesso)
    assert admin_otp.accept(9, buono) is True
    for _ in range(3):
        assert admin_otp.ready(9) is True  # chiedere se e' pronto non riapre un codice usato
        assert admin_otp.accept(9, buono) is False
    assert admin_otp.accept(9, fattore.codice(time=adesso - 30)) is False
    assert admin_otp.accept(8, buono) is False


def test_the_same_code_at_the_same_time_passes_once(fattore):
    codice = fattore.codice()
    richieste = [Richiesta(lambda: (admin_otp.ready(9), admin_otp.accept(9, codice))[1]) for _ in range(6)]
    assert sorted(r.fine() for r in richieste) == [False] * 5 + [True]


def test_a_busy_counter_refuses_without_using_the_code(fattore):
    fuori = fattore.codice(time=int(time.time()) - 30)
    admin_otp.accept(9, fuori)  # crea l'archivio
    codice = fattore.codice()
    with closing(sqlite3.connect(fattore.stato, isolation_level=None)) as db:
        db.execute("BEGIN EXCLUSIVE")
        assert admin_otp.accept(9, codice) is False
        db.execute("ROLLBACK")
    assert admin_otp.accept(9, codice) is True


# ---------------------------------------------------------------- chi non e' amministratore


INVII = {"incidente": ("/admin/shield/action", {"event": "11111111-1111-1111-1111-111111111111", "action": "close"}),
         "etichetta": ("/admin/shield/wine", {"slug": "PROVA", "fingerprint": "impronta"})}


@pytest.mark.integration
@pytest.mark.parametrize("indirizzo, campi", INVII.values(), ids=INVII)
def test_only_an_admin_hears_about_the_second_factor(mondo, monkeypatch, tmp_path, indirizzo, campi):  # noqa: F811
    gettone = csrf_token_for_request(SimpleNamespace(cookies={}))
    monkeypatch.setenv("QRFACILE_ADMIN_OTP_DIR", str(tmp_path))
    monkeypatch.setenv("QRFACILE_ADMIN_OTP_STATE", str(tmp_path / "contatori"))
    monkeypatch.setenv("SHIELD_WINE_ENABLED", "1")
    monkeypatch.delenv("SHIELD_ENFORCEMENT_MODE", raising=False)
    admin = mondo.persona("admin")

    def invia(persona, csrf=gettone):
        return mondo.invia(persona, indirizzo, csrf_token=csrf, otp="123456", **campi)

    # Shield spento, come per default: l'app vera non ha nemmeno queste pagine e, se le avesse, resterebbero chiuse.
    monkeypatch.delenv("SHIELD_ENABLED", raising=False)
    assert invia(admin).status_code == 404 and mondo.apre(admin, "/admin/shield").status_code == 404
    # main.py le aggiunge solo se Shield e' acceso all'avvio: qui le stesse pagine e gli stessi errori in un'app a parte.
    app = FastAPI()
    app.include_router(pannello.router)
    app.add_exception_handler(StarletteHTTPException, error_pages.http_error)
    mondo.client = TestClient(app, follow_redirects=False)
    assert invia(admin).status_code == 404 and mondo.apre(admin, "/admin/shield").status_code == 404
    monkeypatch.setenv("SHIELD_ENABLED", "1")
    risposta = invia(admin)
    assert risposta.status_code == 403 and "Il secondo fattore non è configurato" in risposta.text
    assert str(tmp_path) not in risposta.text and "QRFACILE_ADMIN" not in risposta.text
    senza_gettone = invia(admin, secrets.token_hex(32))
    assert senza_gettone.status_code == 403 and "fattore" not in senza_gettone.text
    for ruolo in ("winery", "studio", "collaborator", "business"):
        persona = mondo.persona(ruolo)
        chiusa = invia(persona)
        assert chiusa.status_code in (302, 303, 403), ruolo
        assert "fattore" not in chiusa.text and "Codice" not in chiusa.text
        # Con la chiave presente la risposta e' la stessa: non si capisce se il fattore c'e'.
        (tmp_path / f"{persona['id']}.key").write_text(TOTP.new().base32_key)
        (tmp_path / f"{persona['id']}.key").chmod(0o600)
        uguale = invia(persona)
        assert (uguale.status_code, uguale.text) == (chiusa.status_code, chiusa.text)


# ---------------------------------------------------------------- incassi


@pytest.mark.integration
def test_every_paid_order_is_counted_once_under_its_true_name(mondo):  # noqa: F811
    chi = (mondo.mia["titolare"]["id"], mondo.mia["id"])
    centesimi = {"live": (1001, 2002), "sandbox": (4004,), "manual": (8008,), "unknown": (16016,)}
    for ambiente, importi in centesimi.items():
        for stato, valori in (("paid", importi), ("pending", (5_000_000,)), ("cancelled", (7_000_000,))):
            for importo in valori:
                mondo.db.execute("""INSERT INTO orders (user_id,billing_winery_id,pack,amount_cents,status,created_at,payment_environment)
                                    VALUES (%s,%s,'start',%s,%s,1,%s)""", (*chi, importo, stato, ambiente))
    testo = re.sub(r"\s+", " ", words(mondo.apre(mondo.persona("admin"), "/admin").text))
    for frase in ("Incassi reali verificati 30.03€", "Pagamenti di prova, non sono soldi veri: 40.04€",
                  "Registrati a mano: 80.08€", "Vecchi ordini, non si sa se reali o di prova: 160.16€"):
        assert testo.count(frase) == 1, testo
    # Un ordine senza ambiente indicato non finisce mai tra quelli reali.
    mondo.db.execute("INSERT INTO orders (user_id,billing_winery_id,pack,amount_cents,status,created_at) VALUES (%s,%s,'start',100,'paid',1)", chi)
    testo = re.sub(r"\s+", " ", words(mondo.apre(mondo.persona("admin"), "/admin").text))
    assert "Incassi reali verificati 30.03€" in testo and "reali o di prova: 161.16€" in testo
