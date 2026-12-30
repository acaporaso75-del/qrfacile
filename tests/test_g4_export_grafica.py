"""Doppio invio della grafica AI, avvisi dei file di stampa e regola unica per scaricare (PostgreSQL)."""
from __future__ import annotations

import html
import io
import re
import zipfile
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import uuid4

import psycopg
import pytest
from fastapi import HTTPException
from psycopg import sql
from psycopg.rows import dict_row

from qrfacile_app import ai_bindings, ai_studio, module_plans
from tests.test_print_send_and_files import OWNER, STUDIO, area, mailbox, two_wines  # noqa: F401 - fixture condivise

pytestmark = pytest.mark.integration
PRINT, ZIP = "/app/labels/printpack.pdf", "/app/labels/export-zip"
DENIED, ASK = "Etichette che puoi vedere ma non scaricare: 1", "chiedi il permesso alla cantina"
NOTE = "LEGGIMI-QR-saltati.txt"

GRAPHICS = """
CREATE TABLE business_cards(slug text, owner_user_id bigint, published jsonb, suspended_at timestamptz);
INSERT INTO business_cards VALUES ('ada',1,'{"first_name":"Ada"}',NULL);
CREATE TABLE ai_studio_designs(id bigserial PRIMARY KEY, owner_id bigint, module text, prompt jsonb, proposals jsonb,
    action text, selected int);
INSERT INTO ai_studio_designs(owner_id,module,prompt,proposals,action,selected) VALUES
    (1,'vcard','{"company":"Prova","logo":"","photo":"","accent":"","guided":true}','["Atelier","Officina","Atelier"]','approve_preview',0);
CREATE TABLE ai_page_bindings(module text, slug text, owner_id bigint, design_id bigint, PRIMARY KEY(module,slug));
CREATE TABLE module_passes(id bigserial PRIMARY KEY, owner_id bigint, sku text, starts_at timestamptz, ends_at timestamptz);
INSERT INTO module_passes(owner_id,sku,starts_at) VALUES (1,'trial',now()-interval '1 hour');
CREATE TABLE module_allocations(pass_id bigint, kind text, resource text, allocated_at timestamptz, PRIMARY KEY(pass_id,kind,resource));
"""


# ---------------------------------------------------------------- «Applica grafica»

@pytest.fixture
def graphics(local_test_database_url, monkeypatch):
    schema = "grafica_" + uuid4().hex

    def connect():
        return psycopg.connect(local_test_database_url, row_factory=dict_row, options=f"-csearch_path={schema}")

    def serialize(cur, uid):
        cur.execute("SELECT pg_advisory_xact_lock(hashtext('module-pass'), %s)", (uid,))
        return cur.execute("SELECT clock_timestamp() AS ts").fetchone()["ts"]

    monkeypatch.setattr(ai_bindings, "pg", connect)
    monkeypatch.setattr(ai_bindings, "available", lambda: True)
    monkeypatch.setattr(ai_studio, "owner", lambda request, key: 1)
    monkeypatch.setattr(ai_studio, "require_csrf", lambda request, token: None)
    monkeypatch.setattr(module_plans, "enabled", lambda: True)
    monkeypatch.setattr(module_plans, "serialize", serialize)
    with psycopg.connect(local_test_database_url, autocommit=True, row_factory=dict_row) as db:
        db.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
        try:
            db.execute(sql.SQL("SET search_path TO {}").format(sql.Identifier(schema)))
            db.execute(GRAPHICS)
            yield db
        finally:
            db.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))


def apply(previous=0, version=1, slug="ada", intent="apply"):
    try:
        return ai_bindings.bind(None, "vcard", version, slug, previous, intent, "t").status_code
    except HTTPException as refused:
        return refused.status_code


def twice(action, together):
    start = Barrier(2)

    def one(_):
        start.wait(10)
        return action()

    if together:
        with ThreadPoolExecutor(max_workers=2) as pool:
            return list(pool.map(one, range(2)))
    return [action(), action()]


def confirmations(db):
    return db.execute("SELECT count(*) AS n FROM module_allocations WHERE kind='ai'").fetchone()["n"]


@pytest.mark.parametrize("together", [True, False], ids=["insieme", "di seguito"])
def test_same_graphic_sent_twice_is_applied_once(graphics, together):
    assert twice(apply, together) == [303, 303]
    assert [r["design_id"] for r in graphics.execute("SELECT design_id FROM ai_page_bindings")] == [1]
    assert confirmations(graphics) == 1


def test_old_window_still_cannot_replace_another_graphic(graphics):
    assert apply() == 303
    graphics.execute("""INSERT INTO ai_studio_designs(owner_id,module,prompt,proposals,action,selected)
                        SELECT owner_id,module,prompt,proposals,action,1 FROM ai_studio_designs WHERE id=1""")
    assert apply(previous=0, version=2) == 409
    assert apply(previous=0, version=1) == 409
    assert apply(slug="altro", version=2) == 404
    assert graphics.execute("SELECT design_id FROM ai_page_bindings").fetchone()["design_id"] == 1
    assert confirmations(graphics) == 1


@pytest.mark.parametrize("together", [True, False], ids=["insieme", "di seguito"])
def test_original_graphic_restored_twice_is_restored_once(graphics, together):
    assert apply() == 303
    assert twice(lambda: apply(previous=1, intent="remove"), together) == [303, 303]
    assert graphics.execute("SELECT count(*) AS n FROM ai_page_bindings").fetchone()["n"] == 0
    assert confirmations(graphics) == 1
    # Una finestra vecchia non rimette la grafica e una pagina non propria resta sconosciuta.
    assert apply(previous=1) == 409
    assert apply(previous=1, slug="altro", intent="remove") == 404


@pytest.mark.parametrize("change", ["suspended_at=now()", "owner_user_id=2", "published=NULL"])
@pytest.mark.parametrize("intent", ["apply", "remove"])
def test_page_no_longer_available_is_not_reported_as_done(graphics, change, intent):
    assert apply() == 303
    if intent == "remove":
        assert apply(previous=1, intent="remove") == 303
    graphics.execute(f"UPDATE business_cards SET {change}")
    assert apply(previous=0 if intent == "apply" else 1, intent=intent) == 404
    assert confirmations(graphics) == 1


def test_old_window_still_cannot_remove_another_graphic(graphics):
    graphics.execute("""INSERT INTO ai_studio_designs(owner_id,module,prompt,proposals,action,selected)
                        SELECT owner_id,module,prompt,proposals,action,1 FROM ai_studio_designs WHERE id=1""")
    assert apply(version=2) == 303
    assert apply(previous=1, version=2, intent="remove") == 409
    graphics.execute("UPDATE ai_page_bindings SET owner_id=2")
    assert apply(previous=1, version=2, intent="remove") == 409
    assert graphics.execute("SELECT design_id FROM ai_page_bindings").fetchone()["design_id"] == 2


# ---------------------------------------------------------------- PDF e ZIP

def zip_files(response):
    assert response.status_code == 200
    with zipfile.ZipFile(io.BytesIO(response.content)) as files:
        return {name: files.read(name) for name in files.namelist()}


@pytest.fixture
def studio(area, two_wines):  # noqa: F811
    """Lo studio scarica il primo vino; del secondo decide ogni prova."""
    area.actor.value = STUDIO

    def second(can_view, can_export):
        area.db.execute("UPDATE label_collaborators SET can_view=%s, can_export=%s WHERE wine_label_id=992", (can_view, can_export))

    area.second = second
    return area


def test_pdf_says_how_many_labels_need_the_permission(studio):
    studio.second(True, False)
    warning = studio.client.get(PRINT)
    assert warning.headers["content-type"].startswith("text/html")
    assert DENIED in warning.text and ASK in warning.text and "QR nel PDF: 1" in warning.text
    link = html.unescape(re.search(r'href="(/app/labels/printpack\.pdf[^"]*)"', warning.text)[1])
    assert studio.client.get(link).headers["content-type"] == "application/pdf"
    # L'avviso segue i filtri scelti.
    assert studio.client.get(PRINT + "?q=rosso").headers["content-type"] == "application/pdf"


def test_zip_says_how_many_labels_need_the_permission(studio):
    studio.second(True, False)
    response = studio.client.get(ZIP + "?ids=91,992")
    files = zip_files(response)
    assert set(files) == {"Rosso_91.png", NOTE} and response.headers["x-qr-saltati"] == "1"
    note = files[NOTE].decode("utf-8")
    assert DENIED in note and ASK in note and "etichetta 992, Bianco: manca il permesso di scaricare" in note


@pytest.mark.parametrize("path", [PRINT, ZIP + "?ids=91,992"])
def test_nothing_left_explains_whom_to_ask(studio, path):
    studio.db.execute("UPDATE label_collaborators SET can_export=false")
    response = studio.client.get(path)
    assert response.status_code == 404
    assert "Etichette che puoi vedere ma non scaricare: 2" in response.json()["detail"] and ASK in response.json()["detail"]


def test_labels_out_of_reach_look_like_labels_that_do_not_exist(studio):
    studio.second(False, False)
    assert studio.client.get(PRINT).headers["content-type"] == "application/pdf"
    real, missing = (studio.client.get(f"{ZIP}?ids=91,{number}") for number in (992, 777))
    assert zip_files(real) == zip_files(missing)
    assert real.headers["x-qr-saltati"] == missing.headers["x-qr-saltati"] == "1"
    note = zip_files(real)[NOTE].decode("utf-8")
    assert "Etichette non trovate tra quelle che puoi vedere: 1" in note
    assert "Bianco" not in note and "992" not in note and ASK not in note
    alone = [studio.client.get(f"{ZIP}?ids={number}") for number in (992, 777)]
    assert [r.status_code for r in alone] == [404, 404] and alone[0].json() == alone[1].json()


def test_labels_over_the_maximum_are_reported(area, two_wines):  # noqa: F811
    warning = area.client.get(PRINT + "?limit=1")
    assert "Etichette oltre il massimo di 1 per file: 1" in warning.text and "QR nel PDF: 1" in warning.text
    assert ASK not in warning.text
    numbers = ",".join(str(n) for n in (91, *range(5000, 5099), 992))
    response = area.client.get(f"{ZIP}?ids={numbers}")
    note = zip_files(response)[NOTE].decode("utf-8")
    assert "Etichette oltre il massimo di 100 per file: 1" in note
    assert "Etichette non trovate tra quelle che puoi vedere: 99" in note
    assert response.headers["x-qr-saltati"] == "100"


def test_one_step_puts_every_label_in_the_same_pdf(area, two_wines):  # noqa: F811
    warning = area.client.get(PRINT + "?limit=1&label_type=back&avviso_letto=0").text
    link = html.unescape(re.search(r'href="([^"]*)">Prepara un solo PDF con tutte</a>', warning)[1])
    assert "label_type=back" in link and "limit=1000" in link
    assert area.client.get(link).headers["content-type"] == "application/pdf"


def test_beyond_the_largest_file_one_chooses_wine_or_lot(area, two_wines):  # noqa: F811
    area.db.execute("""INSERT INTO wine_labels(id,wine_id,winery_id,qr_item_id,label_type,language,active,public_enabled)
                       SELECT 10000+n,71,11,61,'back','it',true,true FROM generate_series(1,1000) AS n""")
    warning = area.client.get(PRINT + "?limit=1000&language=it").text
    assert "Etichette oltre il massimo di 1000 per file: 2" in warning and "Prepara un solo PDF" not in warning
    assert "Scrivi il nome del vino o il lotto: avrai un PDF più piccolo" in warning
    form = re.search(r'<form method="get" action="/app/labels/printpack.pdf">(.*?)</form>', warning, re.S)[1]
    assert re.findall(r'<input[^>]* name="([^"]+)"', form) == ["limit", "language", "q", "lot"]
    answer = area.client.get(PRINT, params={"language": "it", "limit": 1000, "q": "Bianco", "lot": ""})
    assert answer.headers["content-type"] == "application/pdf"


def test_complete_files_carry_no_warning(area, two_wines):  # noqa: F811
    assert area.client.get(PRINT).headers["content-type"] == "application/pdf"
    response = area.client.get(ZIP + "?ids=91,992,91")
    assert set(zip_files(response)) == {"Rosso_91.png", "Bianco_992.png"} and response.headers["x-qr-saltati"] == "0"


# ---------------------------------------------------------------- pagina di esportazione

@pytest.mark.parametrize("path", ["/app/wine/72/export", "/app/wine/72/export/zip"])
@pytest.mark.parametrize("can_view, can_export, expected", [(True, True, 200), (True, False, 403), (False, True, 403), (False, False, 403)])
def test_export_page_uses_the_same_rule_as_the_other_files(studio, path, can_view, can_export, expected):
    studio.second(can_view, can_export)
    assert studio.client.get(path).status_code == expected
    studio.actor.value = OWNER
    assert studio.client.get(path).status_code == 200
