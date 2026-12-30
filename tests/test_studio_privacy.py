"""Uno studio vede solo i propri dati; cantina proprietaria e admin vedono gli studi."""
import secrets
from contextlib import nullcontext

import psycopg
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from test_tenant_isolation import DDL

from qrfacile_app import auth_core, dashboard_ui, db as app_db, label_acl_ui, label_hub_ui, labels_search
from qrfacile_app.modules import switches

ACTORS = {
    "cantina": (1, "winery"), "studio": (3, "studio"), "collaboratore": (4, "collaborator"),
    "admin": (5, "admin"),
}
# Studio 6 ha la ragione sociale, studio 7 solo l'email, studio 8 e' soltanto invitato.
OTHERS = ("Grafica Concorrente", "concorrente@example.invalid", "senza-nome@example.invalid",
          "invitato@example.invalid")
EXTRA = """
ALTER TABLE qr_wines ADD contains_sulfites bool, ADD contains_egg bool, ADD contains_milk bool;
CREATE TEMP TABLE users(id int, email text, role text, admin_active_winery_id int);
INSERT INTO users VALUES (1,'cantina@example.invalid','winery',null),(2,'altra@example.invalid','winery',null),
 (3,'studio@example.invalid','studio',null),(4,'collaboratore@example.invalid','collaborator',null),
 (5,'admin@example.invalid','admin',11),(6,'concorrente@example.invalid','studio',null),
 (7,'senza-nome@example.invalid','studio',null);
CREATE TEMP TABLE studios(user_id int, company_name text);
INSERT INTO studios VALUES (3,'Studio Mio'),(4,'Collaboratore Mio'),(6,'Grafica Concorrente'),(7,'');
INSERT INTO studio_clients(studio_user_id,winery_id,can_view,can_edit,can_create)
 VALUES (6,11,true,true,true),(7,11,true,true,true);
INSERT INTO qr_items(id,slug) VALUES (63,'secondo');
INSERT INTO qr_wines(id,winery_id,qr_item_id,wine_name) VALUES (72,11,63,'Vino Condiviso');
INSERT INTO wine_labels VALUES (92,72,11,63,'front','it',false,0,1,null,null),(93,72,11,63,'back','it',false,0,1,null,null);
CREATE TEMP TABLE label_collaborators(id serial, wine_label_id int, collaborator_user_id int, role text DEFAULT 'studio',
 can_view bool DEFAULT true, can_edit bool DEFAULT true, can_media bool DEFAULT true, can_publish bool DEFAULT false,
 can_export bool DEFAULT false, active bool DEFAULT true, created_at timestamptz DEFAULT now(), updated_at timestamptz DEFAULT now());
INSERT INTO label_collaborators(wine_label_id,collaborator_user_id,active) VALUES
 (91,3,true),(91,4,true),(91,6,true),(91,7,false),(92,3,true),(92,4,true),(92,7,true),(93,6,true);
ALTER TABLE invites ADD winery_id int, ADD invitee_email text, ADD wine_id int, ADD label_id int, ADD status text,
 ADD expires_at timestamptz;
INSERT INTO invites(winery_id,invitee_email,wine_id,label_id,status,expires_at) VALUES (11,'invitato@example.invalid',null,91,'pending',now()+interval '1 day'),
 (11,'invitato@example.invalid',72,92,'pending',now()-interval '1 day'),(11,'invitato@example.invalid',72,92,'accepted',now()+interval '1 day');
"""


@pytest.fixture
def site(local_test_database_url, monkeypatch):
    app = FastAPI()
    monkeypatch.setenv("CSRF_SECRET", secrets.token_hex(32))
    monkeypatch.setattr(switches, "is_enabled", lambda *a: False)
    with psycopg.connect(local_test_database_url, autocommit=True) as db:
        db.execute("SET search_path TO pg_temp")
        db.execute(DDL + EXTRA)
        # Nel database vero il tipo è obbligatorio: questi inviti sono tutti per una sola etichetta.
        db.execute("ALTER TABLE invites ADD invite_type text NOT NULL DEFAULT 'label'")
        for mod in (app_db, auth_core, dashboard_ui, label_acl_ui, label_hub_ui, labels_search):
            monkeypatch.setattr(mod, "pg", lambda: nullcontext(db))
        # Le tabelle temporanee non compaiono nello schema public.
        for mod in (dashboard_ui, label_hub_ui, labels_search):
            monkeypatch.setattr(mod, "_columns", lambda *a: {"invite_type", "wine_id", "label_id", "status"})
            app.include_router(mod.router)
        app.include_router(label_acl_ui.router)

        def login(uid, role):
            email = db.execute("SELECT email FROM users WHERE id=%s", (uid,)).fetchone()[0]
            monkeypatch.setattr(auth_core, "get_current_user",
                                lambda request: dict(id=uid, role=role, email=email))

        with TestClient(app, follow_redirects=False) as client:
            yield client, login, db


@pytest.mark.parametrize("actor", ["studio", "collaboratore"])
@pytest.mark.parametrize("path", ["/app/label/91/acl", "/app/label/92/acl", "/app/dashboard", "/app/labels/search",
                                  "/app/label/91", "/app/label/92"])
def test_studio_does_not_see_other_studios(site, actor, path):
    client, login, _ = site
    login(*ACTORS[actor])
    response = client.get(path)
    assert response.status_code == 200
    for private in OTHERS:
        assert private not in response.text


@pytest.mark.parametrize("path,own", [
    ("/app/label/91/acl", "Studio Mio · studio@example.invalid"),
    ("/app/labels/search", "Assegnata a: Studio Mio"),
    ("/app/dashboard", "Studio Mio"),
    ("/app/label/91", "Studio Mio"),
])
def test_studio_still_sees_itself(site, path, own):
    client, login, _ = site
    login(*ACTORS["studio"])
    assert own in client.get(path).text


@pytest.mark.parametrize("path", ["/app/dashboard", "/app/labels/search"])
@pytest.mark.parametrize("work", ["all", "self", "assigned", "pending"])
def test_studio_filters_and_counts_do_not_reveal_other_studios(site, path, work):
    client, login, _ = site
    login(*ACTORS["studio"])
    text = client.get(path, params={"work": work}).text
    # Inviti ad altri e gestione mista rivelerebbero che lavora anche qualcun altro.
    assert "Invito in attesa" not in text
    assert "Gestione mista" not in text
    assert 'name="work"' not in text
    # Un vecchio link con il filtro non cambia l'elenco dello studio.
    assert "/app/wine/71" in text and "/app/wine/72" in text


@pytest.mark.parametrize("actor", ["cantina", "admin"])
@pytest.mark.parametrize("path,expected", [
    ("/app/label/91/acl", ("Studio Mio", "Grafica Concorrente · concorrente@example.invalid",
                           "senza-nome@example.invalid", "value='6'", "value='7'")),
    ("/app/dashboard", ("Studio Mio", "Grafica Concorrente", "senza-nome@example.invalid", "value='studio:6'",
                        "Invito in attesa", 'name="work"')),
    ("/app/labels/search", ("Studio Mio", "Grafica Concorrente", "senza-nome@example.invalid",
                            "Invito in attesa", 'name="work"')),
])
def test_owner_and_admin_keep_seeing_their_studios(site, actor, path, expected):
    client, login, _ = site
    login(*ACTORS[actor])
    # Senza vini pubblicati la cantina vede la guida: view=full mostra anche i filtri.
    response = client.get(path, params={"view": "full"})
    assert response.status_code == 200
    for value in expected:
        assert value in response.text


@pytest.mark.parametrize("work,present,absent", [("pending", 71, 72), ("assigned", 72, None)])
def test_owner_filters_still_work(site, work, present, absent):
    client, login, _ = site
    login(*ACTORS["cantina"])
    text = client.get("/app/dashboard", params={"work": work}).text
    assert f'id="wine-{present}"' in text
    if absent:
        assert f'id="wine-{absent}"' not in text


@pytest.mark.parametrize("actor", ["cantina", "admin"])
@pytest.mark.parametrize("label_id,other", [(91, "Grafica Concorrente"), (92, "senza-nome@example.invalid")])
def test_label_page_lists_all_studios_to_owner_and_admin(site, actor, label_id, other):
    client, login, _ = site
    login(*ACTORS[actor])
    response = client.get(f"/app/label/{label_id}")
    assert response.status_code == 200
    assert "Studio Mio" in response.text and other in response.text


def test_label_page_speaks_only_of_the_studio_itself(site):
    client, login, _ = site
    login(*ACTORS["studio"])
    text = client.get("/app/label/91").text
    assert "Il tuo accesso" in text
    assert "agli studi grafici" not in text
