"""Menu laterale: una sola voce per pagina all'azienda e «Nuovo…» solo a chi può creare."""
import re

import psycopg
import pytest
from psycopg.rows import dict_row

from qrfacile_app import ui_shell
from qrfacile_app.modules import switches
from tests.test_vertical_modules_migration import _database_url

CREATE = {"/app/new-wine-master", "/app/new-wine"}
CREDITS = {"wine": 1, "generic": 1}


def entries(role, email="studio@example.test"):
    html = ui_shell.page(title="T", subtitle="S", body_html="", user_email=email, role=role, credits=CREDITS)
    return re.findall(r'<a href="([^"]+)" class="navItem">', html)


@pytest.mark.parametrize("link", [True, False])
def test_business_menu_has_one_entry_per_page(monkeypatch, link):
    monkeypatch.setattr(switches, "is_enabled", lambda key: link and key == "link")
    found = entries("business")
    assert len(found) == len(set(found))
    assert found.count("/app/start") == 1
    assert found.count("/app/link") == int(link)


@pytest.fixture
def people(monkeypatch):
    url = _database_url()
    with psycopg.connect(url, autocommit=True) as conn:
        conn.execute("DROP SCHEMA public CASCADE")
        conn.execute("CREATE SCHEMA public")
        conn.execute("""
            CREATE TABLE users (id bigint PRIMARY KEY, email text);
            CREATE TABLE studio_clients (studio_user_id bigint, winery_id bigint, can_view bool, can_create bool);
            INSERT INTO users VALUES (1,'Crea@example.test'),(2,'guarda@example.test'),(3,'nessuna@example.test');
            INSERT INTO studio_clients VALUES (1,10,true,false),(1,11,true,true),(2,10,true,false),(2,11,false,true);
        """)
    monkeypatch.setattr("qrfacile_app.db.pg", lambda: psycopg.connect(url, row_factory=dict_row))


@pytest.mark.parametrize("email,offered", [
    ("crea@example.test", True), ("guarda@example.test", False), ("nessuna@example.test", False), ("ignota@example.test", True),
])
def test_studio_sees_new_entries_only_where_it_may_create(people, email, offered):
    found = set(entries("studio", email))
    assert (CREATE <= found) if offered else not (CREATE & found)
    assert {"/app/start", "/app/dashboard", "/app/billing", "/studio"} <= found


@pytest.mark.parametrize("role", ["winery", "admin"])
def test_owners_and_admins_always_see_the_new_entries(people, role):
    assert CREATE <= set(entries(role, "guarda@example.test"))


def test_a_failed_reading_keeps_the_entries(monkeypatch):
    def broken():
        raise RuntimeError("database non raggiungibile")

    monkeypatch.setattr("qrfacile_app.db.pg", broken)
    assert CREATE <= set(entries("studio"))
