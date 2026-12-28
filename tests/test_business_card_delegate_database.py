"""Condivisione di un biglietto con un collega, sul database di prova."""
import os
from contextlib import nullcontext
from uuid import uuid4

import psycopg
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict
from psycopg.rows import dict_row

from qrfacile_app import business_card_ui as ui

SLUG = "a" * 24
USERS = {1: "winery", 2: "studio", 3: "business", 4: "business", 5: "business", 6: "collaborator", 7: "admin"}


@pytest.fixture
def cards(monkeypatch):
    url = os.getenv("QRFACILE_TEST_DATABASE_URL", "").strip()
    if not url:
        pytest.skip("QRFACILE_TEST_DATABASE_URL non configurata")
    config = conninfo_to_dict(url)
    if config.get("host") not in ("127.0.0.1", "localhost", "::1") or not config.get("dbname", "").startswith("qrfacile_test_"):
        pytest.fail("Serve un database di prova locale")
    monkeypatch.setenv("QRFACILE_VCARD_PILOT", "1")
    monkeypatch.setenv("QRFACILE_VCARD_CUSTOMERS", "1")
    monkeypatch.setenv("CSRF_SECRET", "c" * 32)
    schema = "cards_test_" + uuid4().hex
    with psycopg.connect(url, autocommit=True, row_factory=dict_row) as conn:
        conn.execute(sql.SQL("CREATE SCHEMA {0}; SET search_path TO {0}").format(sql.Identifier(schema)))
        try:
            conn.execute("""CREATE TABLE users(id bigint PRIMARY KEY,email text,role text,email_verified int);
                CREATE TABLE business_cards(slug text PRIMARY KEY,owner_user_id bigint,editor_user_id bigint,draft jsonb,
                  published jsonb,revision bigint DEFAULT 1,updated_at timestamptz,published_at timestamptz,suspended_at timestamptz);""")
            for uid, role in USERS.items():
                # L'utente 5 non ha ancora verificato l'email.
                conn.execute("INSERT INTO users VALUES (%s,%s,%s,%s)", (uid, f"u{uid}@example.invalid", role, int(uid != 5)))
            monkeypatch.setattr(ui, "db", lambda: nullcontext(conn))
            monkeypatch.setattr(ui, "require_csrf", lambda *a: None)
            app = FastAPI()
            app.include_router(ui.router)
            client = TestClient(app, follow_redirects=False)

            def act(uid):
                def allowed(request, roles):
                    # Come nell'accesso vero: il collaboratore vale come uno studio.
                    role = "studio" if USERS[uid] == "collaborator" else USERS[uid]
                    assert role in roles
                    request.state._auth_user = {"id": uid, "role": role}
                    return request.state._auth_user
                monkeypatch.setattr("qrfacile_app.auth_core.require_any_role", allowed)
                return client

            def share(owner, editor, code=None):
                conn.execute("DELETE FROM business_cards")
                conn.execute("INSERT INTO business_cards(slug,owner_user_id,draft) VALUES (%s,%s,'{\"first_name\":\"Ada\",\"last_name\":\"Prova\"}')", (SLUG, owner))
                reply = act(owner).post(f"/app/business-cards/{SLUG}/delegate", data={
                    "revision": "1", "editor_email": f"u{editor}@example.invalid",
                    "editor_code": code or ui.collaborator_code(editor)})
                return reply.status_code, conn.execute("SELECT editor_user_id AS e FROM business_cards").fetchone()["e"]

            yield act, share
        finally:
            conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))


@pytest.mark.parametrize("owner,editor", [(1, 3), (2, 3), (3, 4), (3, 1), (3, 2), (3, 6), (1, 6)])
def test_companies_share_and_receive_cards(cards, owner, editor):
    act, share = cards
    assert share(owner, editor) == (303, editor)
    page = act(editor).get("/app/business-cards")
    assert page.status_code == 200 and "Modifica bozza condivisa" in page.text


@pytest.mark.parametrize("editor,code", [(4, "0" * 16), (5, None), (7, None), (3, None)])
def test_sharing_is_refused_without_a_verified_matching_account(cards, editor, code):
    _, share = cards
    assert share(3, editor, code) == (422, None)


def test_an_unverified_company_cannot_open_cards(cards):
    act, _ = cards
    assert act(5).get("/app/business-cards").status_code == 403
