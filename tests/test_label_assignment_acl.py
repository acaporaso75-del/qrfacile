"""Assegnazione della singola etichetta. PostgreSQL con tabelle temporanee, nessun dato reale.

Lo studio collegato alla cantina ma non assegnato all'etichetta non legge e non modifica
immagini, conformità e storico. Gli effetti sono verificati su righe e file.
"""
import json
from contextlib import nullcontext

import pytest
from fastapi import Request
from test_tenant_isolation import exercise, tenants  # noqa: F401 - fixture condivisa

from qrfacile_app import (
    auth_core, csrf_core, db as app_db, label_compliance_ui, label_history_ui, premium_ui,
)
from qrfacile_app.services import collaboration_access

ACTORS = {
    "proprietario": (1, "winery"),
    "altra_cantina": (2, "winery"),
    "studio_lettura": (3, "studio"),
    "collaboratore": (4, "collaborator"),
    "admin": (5, "admin"),
    "studio_non_assegnato": (6, "studio"),
    "studio_disattivato": (7, "studio"),
    "studio_solo_collegato": (8, "studio"),
}
READERS = {"proprietario", "admin", "collaboratore", "studio_lettura"}
EDITORS = {"proprietario", "admin", "collaboratore"}
EXTRA = """
INSERT INTO studio_clients(studio_user_id,winery_id,can_view,can_edit,can_create) VALUES
 (6,11,true,true,true),(7,11,true,true,true),(8,11,true,true,false);
CREATE TEMP TABLE label_collaborators(id serial, wine_label_id int, collaborator_user_id int, role text,
 can_view bool, can_edit bool, can_media bool, can_export bool, can_publish bool,
 commission_rate numeric, active bool, created_at timestamptz, updated_at timestamptz);
CREATE UNIQUE INDEX ON label_collaborators(wine_label_id, collaborator_user_id) WHERE active;
INSERT INTO label_collaborators(wine_label_id,collaborator_user_id,can_view,can_edit,can_media,can_export,active) VALUES
 (91,3,true,false,false,false,true),(91,4,true,true,true,true,true),(91,7,true,true,true,true,false);
CREATE TEMP TABLE invitation_grants(id serial, invitation_id int, user_id int, scope_type text,
 scope_id int, permissions jsonb, active bool, created_at timestamptz);
CREATE TEMP TABLE users(id int, email text, role text);
INSERT INTO users VALUES (1,'a@example.invalid','winery'),(6,'s@example.invalid','studio'),(8,'t@example.invalid','studio');
CREATE TEMP TABLE studios(user_id int, company_name text);
CREATE TEMP TABLE wine_label_history(id int, wine_label_id int, actor_user_id int, snapshot jsonb, created_at bigint);
INSERT INTO wine_label_history VALUES (1,91,1,'{"title_override":"Titolo storico","public_enabled":false}',1);
CREATE TEMP TABLE subscriptions(user_id int, winery_id int, plan text, status text, expires_at bigint);
ALTER TABLE credit_ledger ADD reason text, ADD ref_table text, ADD ref_id int, ADD created_at bigint;
ALTER TABLE qr_items ALTER id SET DEFAULT 63, ADD winery_id int, ADD title text, ADD has_back int,
 ADD created_at bigint, ADD updated_at bigint;
ALTER TABLE qr_wines ALTER id SET DEFAULT 72, ADD expires_at bigint, ADD created_at bigint;
ALTER TABLE wine_labels ALTER id SET DEFAULT 92, ADD active bool, ADD created_at bigint;
"""
WINE_ROUTES = [
    ("GET", "images"),
    ("GET", "compliance"),
    ("POST", "images/upload"),
    ("POST", "images/delete"),
    ("POST", "compliance/add-ingredient"),
    ("POST", "compliance/add-allergen"),
    ("POST", "compliance/save"),
]


@pytest.fixture
def acl(tenants, tmp_path, monkeypatch):  # noqa: F811
    client, snapshot, db = tenants
    db.execute(EXTRA)
    monkeypatch.setenv("UPLOADS_DIR", str(tmp_path))
    for mod in (app_db, collaboration_access, label_compliance_ui, label_history_ui):
        monkeypatch.setattr(mod, "pg", lambda: nullcontext(db))
    for mod in (label_compliance_ui, label_history_ui):
        client.app.include_router(mod.router)

    def login(name):
        uid, role = ACTORS[name]
        monkeypatch.setattr(auth_core, "get_current_user", lambda request: dict(id=uid, role=role))

    return client, snapshot, db, login


def token():
    return csrf_core.csrf_token_for_request(Request({"type": "http", "headers": []}))


def reached(method, response):
    """La rotta è arrivata in fondo: pagina, oppure ritorno alla pagina del vino."""
    if method == "GET":
        return response.status_code == 200
    return response.status_code == 303 and response.headers["location"].startswith("/app/wine/")


@pytest.mark.parametrize("actor", ACTORS)
@pytest.mark.parametrize("method,path", WINE_ROUTES)
def test_wine_images_and_compliance_need_label_assignment(acl, method, path, actor):
    client, snapshot, db, login = acl
    login(actor)
    before = snapshot()
    response = exercise(client, method, f"wine/71/{path}")
    if actor in (READERS if method == "GET" else EDITORS):
        assert reached(method, response), (response.status_code, response.headers.get("location"))
        if method == "POST" and path != "compliance/save":
            assert snapshot() != before
        if path == "images/upload":
            assert response.headers["location"].endswith("msg=Caricato")
    else:
        assert response.status_code == 403
        assert snapshot() == before


@pytest.mark.parametrize("actor", ACTORS)
@pytest.mark.parametrize("action", ["move-ingredient", "remove-ingredient", "remove-allergen"])
def test_mandatory_data_corrections_need_label_assignment(acl, action, actor):
    """Rotte arrivate con la PR 24: stesso controllo delle altre scritture sul vino."""
    client, snapshot, db, login = acl
    login(actor)
    before = snapshot()
    response = exercise(client, "POST", f"wine/71/compliance/{action}")
    if actor in EDITORS:
        assert reached("POST", response), (response.status_code, response.headers.get("location"))
    else:
        assert response.status_code == 403
        assert snapshot() == before


@pytest.mark.parametrize("actor", ACTORS)
@pytest.mark.parametrize("page", ["history", "compliance"])
def test_label_pages_need_label_assignment(acl, page, actor):
    client, snapshot, db, login = acl
    login(actor)
    before = snapshot()
    response = client.get(f"/app/label/91/{page}")
    assert response.status_code == (200 if actor in READERS else 403)
    assert snapshot() == before


def title(db):
    return db.execute("SELECT title_override FROM wine_labels WHERE id=91").fetchone()[0]


@pytest.mark.parametrize("actor", ACTORS)
def test_rollback_is_a_protected_post(acl, actor):
    client, snapshot, db, login = acl
    login(actor)
    before = snapshot()
    response = client.post("/app/label/91/rollback/1", data={"csrf_token": token()})
    if actor in EDITORS:
        assert response.status_code == 303
        assert response.headers["location"].startswith("/app/label/91/history")
        assert title(db) == "Titolo storico"
    else:
        assert response.status_code == 403
        assert snapshot() == before


@pytest.mark.parametrize("now,stored", [(False, True), (True, False), (True, None)])
@pytest.mark.parametrize("actor", sorted(EDITORS))
def test_rollback_and_public_state(acl, actor, now, stored):
    """Il testo torna per chi modifica; lo stato pubblico segue lo storico solo per chi può pubblicare."""
    client, _, db, login = acl
    saved = {"title_override": "Titolo storico"} | ({} if stored is None else {"public_enabled": stored})
    db.execute("UPDATE wine_labels SET public_enabled=%s WHERE id=91", (now,))
    db.execute("UPDATE wine_label_history SET snapshot=%s::jsonb WHERE id=1", (json.dumps(saved),))
    login(actor)
    assert client.post("/app/label/91/rollback/1", data={"csrf_token": token()}).status_code == 303
    assert title(db) == "Titolo storico"
    expected = now if actor == "collaboratore" else bool(stored)
    assert db.execute("SELECT public_enabled FROM wine_labels WHERE id=91").fetchone()[0] is expected


def test_old_rollback_get_changes_nothing(acl):
    client, snapshot, db, login = acl
    login("proprietario")
    before = snapshot()
    response = client.get("/app/label/91/rollback/1")
    assert snapshot() == before
    assert response.status_code == 405


@pytest.mark.parametrize("data", [{}, {"csrf_token": "sbagliato"}])
def test_rollback_without_valid_csrf_changes_nothing(acl, data):
    client, snapshot, db, login = acl
    login("proprietario")
    before = snapshot()
    response = client.post("/app/label/91/rollback/1", data=data, headers={"origin": "http://testserver"})
    assert response.status_code == 403
    assert snapshot() == before


def test_history_page_offers_a_form_with_csrf(acl):
    client, _, _, login = acl
    login("proprietario")
    html = client.get("/app/label/91/history").text
    assert '<form method="post" action="/app/label/91/rollback/1">' in html
    assert f'name="csrf_token" value="{token()}"' in html
    assert 'href="/app/label/91/rollback/' not in html


def test_studio_keeps_access_to_the_wine_it_just_created(acl, monkeypatch):
    """Il nuovo vino non ha ancora etichette: nessuno può esservi assegnato."""
    client, snapshot, db, login = acl
    # Le tabelle temporanee non stanno nello schema public letto da _columns.
    monkeypatch.setattr(premium_ui, "_columns", lambda cur, table: {
        "qr_item_id", "winery_id", "wine_name", "expires_at", "created_at", "updated_at"})
    login("studio_non_assegnato")
    created = exercise(client, "POST", "new-wine")
    assert (created.status_code, created.headers["location"]) == (303, "/app/wine/72/compliance#ingredienti")
    for method, path in WINE_ROUTES:
        response = exercise(client, method, f"wine/72/{path}")
        assert reached(method, response), (method, path, response.status_code)

    # Uno studio collegato che non può creare vini resta fuori anche senza etichette.
    login("studio_solo_collegato")
    before = snapshot()
    for method, path in WINE_ROUTES:
        assert exercise(client, method, f"wine/72/{path}").status_code == 403, (method, path)
    assert snapshot() == before

    # La prima etichetta creata dallo studio gli viene assegnata: l'accesso continua.
    login("studio_non_assegnato")
    db.execute("BEGIN")  # come con la vera pg(): tutto in una transazione, che la pagina conferma
    client.post("/app/new-label/create", data={"wine_id": 72}, headers={"x-csrf-token": token()})
    assert db.execute("SELECT collaborator_user_id FROM label_collaborators WHERE wine_label_id=92 AND active").fetchall() == [(6,)]
    assert exercise(client, "GET", "wine/72/images").status_code == 200

    # Se la cantina ritira l'assegnazione, aver creato il vino non basta più.
    db.execute("UPDATE label_collaborators SET active=false WHERE wine_label_id=92")
    before = snapshot()
    for method, path in WINE_ROUTES:
        assert exercise(client, method, f"wine/72/{path}").status_code == 403, (method, path)
    assert snapshot() == before
