"""Indirizzo del visitatore, limite dei tentativi di accesso e origine dei moduli."""
from __future__ import annotations

import secrets
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace

import psycopg
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from psycopg.rows import dict_row
from starlette.requests import Request

from qrfacile_app import auth_routes, invitation_acceptance_ui, legal_acceptance_ui, legal_core

SQL = Path(__file__).resolve().parents[1] / "sql"
EMAIL = "cantina@example.invalid"
PASSWORD = secrets.token_urlsafe(16)
WRONG = secrets.token_urlsafe(16)
HOME, OFFICE, THIRD = "203.0.113.5", "198.51.100.7", "203.0.113.200"
PROXY = "192.168.7.2"
READERS = {
    "registrazione": legal_core.client_ip,
    "accettazione": legal_acceptance_ui._client_ip,
    "accesso": auth_routes._login_client_ip,
}


def seen(reader, peer, *forwarded):
    return READERS[reader](Request({
        "type": "http", "client": (peer, 1) if peer else None,
        "headers": [(b"x-forwarded-for", value.encode()) for value in forwarded],
    }))


# --- indirizzo --------------------------------------------------------------

@pytest.fixture(autouse=True)
def no_declared_proxies(monkeypatch):
    monkeypatch.delenv("QRFACILE_TRUSTED_PROXIES", raising=False)


@pytest.mark.parametrize("reader", READERS)
@pytest.mark.parametrize("peer,forwarded,expected", [
    (HOME, (), HOME),
    # Collegamento diretto: vale l'indirizzo del collegamento.
    (HOME, (THIRD,), HOME),
    # Proxy sulla rete interna: conta cio' che ha scritto lui, l'ultimo valore.
    (PROXY, (HOME,), HOME),
    (PROXY, (f"{THIRD}, {HOME}",), HOME),
    (PROXY, (THIRD, HOME), HOME),
    ("127.0.0.1", (f"{HOME}, {PROXY}",), HOME),
    ("::ffff:192.168.7.2", (HOME,), HOME),
    # Valore illeggibile: resta l'ultimo indirizzo certo.
    (PROXY, ("sconosciuto",), PROXY),
    (PROXY, (f"{THIRD}, sconosciuto",), PROXY),
    (PROXY, (), PROXY),
    # Collegamento locale senza indirizzo (socket).
    (None, (HOME,), HOME),
])
def test_address_is_the_one_written_by_the_nearest_proxy(reader, peer, forwarded, expected):
    assert seen(reader, peer, *forwarded) == expected


@pytest.mark.parametrize("reader", READERS)
def test_declared_proxies_replace_the_default(reader, monkeypatch):
    monkeypatch.setenv("QRFACILE_TRUSTED_PROXIES", f"{PROXY}, 198.51.100.0/24")
    assert seen(reader, PROXY, HOME) == HOME
    assert seen(reader, PROXY, f"{HOME}, {OFFICE}") == HOME
    assert seen(reader, "192.168.7.3", HOME) == "192.168.7.3"


def test_a_wrong_proxy_list_is_reported_without_guessing(monkeypatch):
    monkeypatch.setenv("QRFACILE_TRUSTED_PROXIES", "192.168.7.2, proxy-interno")
    with pytest.raises(RuntimeError, match="QRFACILE_TRUSTED_PROXIES"):
        seen("accesso", PROXY, HOME)


def test_login_groups_the_addresses_of_one_ipv6_line():
    first, second = seen("accesso", "2001:db8:1:2::1"), seen("accesso", "2001:db8:1:2:ffff::9")
    assert first == second != seen("accesso", "2001:db8:1:3::1")
    assert seen("registrazione", "2001:db8:1:2::1") == "2001:db8:1:2::1"


# --- limite dei tentativi ---------------------------------------------------

@pytest.fixture()
def db(local_test_database_url, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", local_test_database_url)
    with psycopg.connect(local_test_database_url, autocommit=True, row_factory=dict_row) as conn:
        conn.execute("DROP SCHEMA public CASCADE")
        conn.execute("CREATE SCHEMA public")
        conn.execute("""
            CREATE TABLE users(id bigint PRIMARY KEY, email text, pass_hash text, role text,
              email_verified int, email_verification_required int);
            CREATE TABLE sessions(token text PRIMARY KEY, user_id bigint, created_at bigint);
            CREATE TABLE password_reset_tokens(id bigserial PRIMARY KEY, user_id bigint, token_hash text,
              created_at bigint, expires_at bigint, used_at bigint, request_ip text);
        """)
        conn.execute((SQL / "2026_login_rate_limit.sql").read_text(encoding="utf-8"))
        conn.execute("INSERT INTO users VALUES (1,%s,%s,'winery',1,0)",
                     (EMAIL, auth_routes.pbkdf2_sha256.hash(PASSWORD)))
        yield conn


@pytest.fixture()
def site():
    app = FastAPI()
    app.include_router(auth_routes.router)
    return app


def login(app, address=HOME, password=PASSWORD, email=EMAIL, headers=None):
    client = TestClient(app, client=(address, 1), follow_redirects=False)
    return client.post("/login", data={"email": email, "password": password}, headers=headers)


def limited(answer):
    """Tentativo respinto dal limite: nessuna sessione e indicazione su come proseguire."""
    return (answer.status_code == 200 and "set-cookie" not in answer.headers
            and "Riprova tra 15 minuti" in answer.text)


def fill(db, count, *, email=EMAIL, address=HOME, age=0):
    db.execute("INSERT INTO login_failures(identity_hash,client_ip,created_at) "
               "SELECT %s,%s,%s FROM generate_series(1,%s)",
               (auth_routes._login_identity_hash(email), address, auth_routes.now() - age, count))


def sessions(db):
    return db.execute("SELECT count(*) AS n FROM sessions").fetchone()["n"]


@pytest.mark.integration
def test_errors_from_one_address_do_not_close_the_account_elsewhere(db, site):
    for _ in range(10):
        assert "Email o password sbagliate" in login(site, OFFICE, WRONG).text
    refused = login(site, OFFICE)
    assert limited(refused) and sessions(db) == 0
    assert "/forgot-password" in refused.text
    assert login(site, HOME).status_code == 303 and sessions(db) == 1
    # I due indirizzi restano contati separatamente.
    assert limited(login(site, OFFICE, WRONG))


@pytest.mark.integration
def test_clients_behind_the_same_proxy_have_separate_counters(db, site):
    for _ in range(10):
        login(site, PROXY, WRONG, headers={"x-forwarded-for": OFFICE})
    assert limited(login(site, PROXY, headers={"x-forwarded-for": OFFICE}))
    assert login(site, PROXY, headers={"x-forwarded-for": HOME}).status_code == 303
    assert {r["client_ip"] for r in db.execute("SELECT client_ip FROM login_failures")} == {OFFICE}


@pytest.mark.integration
def test_refusal_is_the_same_for_unknown_accounts(db, site):
    unknown = "nessuno@example.invalid"
    fill(db, 10)
    fill(db, 10, email=unknown)
    known, missing = login(site, password=WRONG), login(site, password=WRONG, email=unknown)
    assert limited(known) and known.text == missing.text


@pytest.mark.integration
def test_limits_per_address_and_for_the_whole_account_still_hold(db, site):
    fill(db, 50, email="altri@example.invalid", address=OFFICE)
    assert limited(login(site, OFFICE))
    assert login(site, HOME).status_code == 303
    for number in range(20):
        fill(db, 5, address=f"198.51.100.{number + 20}")
    assert limited(login(site, HOME))
    db.execute("UPDATE login_failures SET created_at=created_at-901")
    assert login(site, HOME).status_code == 303


@pytest.mark.integration
def test_parallel_attempts_cannot_exceed_the_limit(db, site):
    fill(db, 6)
    with ThreadPoolExecutor(max_workers=8) as pool:
        refused = list(pool.map(lambda _n: limited(login(site, password=WRONG)), range(8)))
    assert sorted(refused) == [False] * 4 + [True] * 4
    assert db.execute("SELECT count(*) AS n FROM login_failures").fetchone()["n"] == 10


@pytest.mark.integration
def test_password_is_checked_without_holding_database_locks(db, site, monkeypatch):
    held = []

    def verify(password, stored):
        held.append(db.execute(
            "SELECT count(*) AS n FROM pg_locks WHERE locktype='advisory' AND database="
            "(SELECT oid FROM pg_database WHERE datname=current_database())").fetchone()["n"])
        return True

    monkeypatch.setattr(auth_routes, "pbkdf2_sha256", SimpleNamespace(verify=verify))
    assert login(site).status_code == 303
    assert held == [0]


@pytest.mark.integration
def test_successful_login_clears_only_its_own_errors(db, site):
    fill(db, 9)
    fill(db, 3, address=OFFICE)
    fill(db, 2, email="altri@example.invalid")
    assert login(site).status_code == 303
    rows = db.execute("SELECT client_ip, count(*) AS n FROM login_failures GROUP BY 1 ORDER BY 1").fetchall()
    assert rows == [{"client_ip": OFFICE, "n": 3}, {"client_ip": HOME, "n": 2}]


@pytest.mark.integration
def test_password_recovery_reopens_the_account(db, site):
    fill(db, 10)
    fill(db, 1, email="altri@example.invalid")
    token, renewed = secrets.token_urlsafe(32), secrets.token_urlsafe(16)
    db.execute("INSERT INTO password_reset_tokens(user_id,token_hash,created_at,expires_at) VALUES (1,%s,%s,%s)",
               (auth_routes._token_hash(token), auth_routes.now(), auth_routes.now() + 600))
    assert limited(login(site))
    client = TestClient(site, client=(HOME, 1), follow_redirects=False)
    done = client.post("/reset-password", data={"token": token, "password": renewed, "password_confirm": renewed})
    assert done.headers["location"] == "/login?reset=1"
    assert login(site, password=renewed).status_code == 303
    assert db.execute("SELECT count(*) AS n FROM login_failures").fetchone()["n"] == 1


# --- origine dei moduli -----------------------------------------------------

FOREIGN = [{"origin": "https://altro.example"}, {"origin": "null"}, {"origin": "http://testserver.altro.example"},
           {"referer": "https://altro.example/testserver"}]


@pytest.mark.integration
@pytest.mark.parametrize("headers", FOREIGN)
def test_login_from_another_site_is_refused(db, site, headers):
    answer = login(site, headers=headers)
    assert answer.status_code == 403 and "set-cookie" not in answer.headers
    assert sessions(db) == 0 and not db.execute("SELECT 1 FROM login_failures").fetchone()


@pytest.mark.integration
@pytest.mark.parametrize("headers", [
    {"origin": "http://testserver"},
    # HTTPS chiuso dal proxy: l'app vede http, il browser dichiara https.
    {"origin": "https://testserver"},
    {"origin": "https://www.sito.example"},
    {"referer": "http://testserver/login"},
])
def test_login_from_our_own_page_is_accepted(db, site, headers):
    site.state.app_base_url = "https://www.sito.example"
    assert login(site, headers=headers).status_code == 303 and sessions(db) == 1


@pytest.mark.parametrize("headers,expected", [(h, 403) for h in [{}, *FOREIGN]] + [
    ({"origin": "http://testserver"}, 303), ({"referer": "http://testserver/app"}, 303)])
def test_invitation_is_accepted_only_from_our_own_page(monkeypatch, headers, expected):
    accepted = []
    monkeypatch.setattr(invitation_acceptance_ui, "require_any_role",
                        lambda *_a: {"id": 2, "role": "studio", "email": "studio@example.invalid"})
    monkeypatch.setattr(invitation_acceptance_ui, "accept_invite_for_existing_studio",
                        lambda **kw: accepted.append(kw) or {"winery_id": 100})
    monkeypatch.setattr(invitation_acceptance_ui, "write_audit_event", lambda **_kw: None)
    app = FastAPI()
    app.include_router(invitation_acceptance_ui.router)
    answer = TestClient(app, follow_redirects=False).post("/app/invite/studio/accept/prova", headers=headers)
    assert answer.status_code == expected and len(accepted) == (expected == 303)
