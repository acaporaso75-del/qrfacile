"""Verifica indipendente della pagina «Dati dell'etichetta»: accessi, rimando al lotto e dati già presenti sull'etichetta.

PostgreSQL con tabelle temporanee, nessun dato reale.
"""
import re

import pytest
from test_label_assignment_acl import (  # noqa: F401 - fixture condivise
    ACTORS,
    READERS,
    acl,
    tenants,
)

from qrfacile_app import label_compliance_ui

LINK = "Apri i dati obbligatori"
OLD = """
CREATE TEMP TABLE label_nutrition(label_id int, energy_kj int, energy_kcal int, fat numeric, updated_at bigint);
CREATE TEMP TABLE label_ingredients(label_id int, ingredient_id int);
CREATE TEMP TABLE label_allergens(label_id int, allergen_id int, custom_text text);
CREATE TEMP TABLE label_recycle_items(label_id int, component text, product text, code text, note text);
"""


@pytest.fixture
def old(acl, monkeypatch):  # noqa: F811
    """Le quattro tabelle ci sono. Quelle temporanee non stanno nello schema public letto da _cols."""
    client, _, db, login = acl
    db.execute(OLD)
    monkeypatch.setattr(label_compliance_ui, "_cols", lambda cur, table: {
        r["column_name"] for r in cur.execute(
            "SELECT attname AS column_name FROM pg_attribute WHERE attrelid=%s::regclass AND attnum>0", (table,))})
    login("proprietario")
    return client, db


@pytest.mark.parametrize("actor", ACTORS)
def test_the_link_to_the_lot_follows_the_access_to_the_label(acl, actor):  # noqa: F811
    """Chi vede la pagina apre anche il lotto; chi non la vede non riceve nemmeno il rimando."""
    client, snapshot, _, login = acl
    login(actor)
    before = snapshot()
    page = client.get("/app/label/91/compliance")
    if actor in READERS:
        href = re.search(r'href="([^"]+)">' + LINK, page.text).group(1)
        assert href == "/app/wine/71/compliance"
        lot = client.get(href)
        assert lot.status_code == 200
        # In sola lettura il lotto si apre con i campi bloccati.
        assert ("complianceReadOnly\">" in lot.text) is (actor == "studio_lettura")
    else:
        assert page.status_code == 403 and "/app/wine/" not in page.text
        assert client.get("/app/wine/71/compliance").status_code == 403
    assert snapshot() == before


def test_label_without_its_lot_is_not_found(acl):  # noqa: F811
    client, _, db, login = acl
    login("proprietario")
    for wine in (None, 999):
        db.execute("UPDATE wine_labels SET wine_id=%s WHERE id=91", (wine,))
        assert client.get("/app/label/91/compliance").status_code == 404


def test_empty_tables_send_to_the_lot(old):
    client, _ = old
    html = client.get("/app/label/91/compliance").text
    assert LINK in html
    assert "Nessun allergene" not in html and "Nessun ingrediente" not in html


ROWS = {
    "valori": ("INSERT INTO label_nutrition VALUES (91,321,77,0,1)", "321 kJ / 77 kcal"),
    "ingredienti": ("INSERT INTO label_ingredients VALUES (91,1)", "Test"),
    "allergeni": ("INSERT INTO label_allergens VALUES (91,NULL,'Solfiti vecchi')", "Solfiti vecchi"),
    "riciclo": ("INSERT INTO label_recycle_items VALUES (91,'Tappo','Sughero','FOR 51','')", "FOR 51"),
}


@pytest.mark.parametrize("kind", ROWS)
def test_data_already_on_the_label_stay_visible(old, kind):
    client, db = old
    sql, shown = ROWS[kind]
    db.execute(sql)
    assert shown in client.get("/app/label/91/compliance").text


@pytest.mark.parametrize("kind", ["valori", "ingredienti", "riciclo"])
@pytest.mark.xfail(strict=True, reason="Con dati solo parziali sull'etichetta la pagina scrive ancora «Nessun allergene» e non rimanda al lotto")
def test_partial_data_on_the_label_do_not_deny_the_lot(old, kind):
    client, db = old
    db.execute(ROWS[kind][0])
    html = client.get("/app/label/91/compliance").text
    assert "Nessun allergene" not in html or LINK in html
