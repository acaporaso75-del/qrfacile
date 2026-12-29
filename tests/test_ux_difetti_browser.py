"""Difetti visti con un browser vero: avvisi, pulsanti e scelte devono dire e fare la stessa cosa."""
from contextlib import nullcontext

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from test_studio_privacy import site as studio_site  # noqa: F401 - fixture condivisa
from test_ux_controllo_pubblicazione import STATES, site as wine_site  # noqa: F401 - fixture condivisa
from test_ux_nuovo_lotto import WINERY, label_state, labels, open_label_page, shop  # noqa: F401 - fixture condivise

from qrfacile_app import (
    admin_home_ui, auth_core, context_ui, csrf_core, error_pages, export_qr_ui, main, studio_area, wine_hub_ui,
)

EXPIRED = "La sessione è scaduta. Accedi di nuovo."
ASK_WINERY = "Per scaricare il QR chiedi il permesso alla cantina."


# ---------------------------------------------------------------- 1. sessione scaduta


@pytest.fixture
def browser(monkeypatch):
    monkeypatch.setattr(auth_core, "_session_user_id", lambda token: None)
    with TestClient(main.app, follow_redirects=False) as client:
        yield client


def test_expired_session_is_explained_and_keeps_the_page(browser):
    browser.cookies.set(auth_core.COOKIE, "scaduta")
    answer = browser.get("/app/dashboard?q=rosso")
    assert answer.status_code == 303
    login = browser.get(answer.headers["location"]).text
    assert EXPIRED in login and "<b>OK:</b> La sessione" not in login
    assert 'name="next" value="/app/dashboard?q=rosso"' in login


def test_first_visit_does_not_talk_about_an_expired_session(browser):
    answer = browser.get("/app/dashboard")
    assert answer.headers["location"] == "/login?next=/app/dashboard"
    assert EXPIRED not in browser.get(answer.headers["location"]).text


def test_browser_remembers_the_session_a_little_longer_than_the_server():
    """Altrimenti alla scadenza il cookie sparisce e l'avviso non può comparire."""
    assert auth_core.SESSION_COOKIE_MAX_AGE_SECONDS > auth_core.SESSION_MAX_AGE_SECONDS


# ---------------------------------------------------------------- 2. pulsante Scarica QR dello studio


@pytest.fixture
def studio(studio_site, monkeypatch):  # noqa: F811
    client, login, db = studio_site
    db.execute("ALTER TABLE studio_clients ADD recommended_pack text")
    for mod in (studio_area, export_qr_ui):
        monkeypatch.setattr(mod, "pg", lambda: nullcontext(db))
        client.app.include_router(mod.router)
    login(3, "studio")
    return client, db


def test_studio_without_export_permission_gets_an_explanation(studio):
    client, _ = studio
    for path in ("/studio/winery/11", "/app/dashboard"):
        text = client.get(path).text
        assert "Vino Condiviso" in text and ASK_WINERY in text
        assert "tab=export" not in text and "/export" not in text
    assert client.get("/app/wine/71/export").status_code == 403


def test_studio_with_export_permission_keeps_the_button_on_that_wine_only(studio):
    client, db = studio
    db.execute("UPDATE label_collaborators SET can_export=true WHERE wine_label_id=91 AND collaborator_user_id=3")
    for path in ("/studio/winery/11", "/app/dashboard"):
        text = client.get(path).text
        assert "/app/wine/71?tab=export" in text
        assert "/app/wine/72?tab=export" not in text and ASK_WINERY in text


@pytest.mark.parametrize("change", ["active=false", "collaborator_user_id=6"])
def test_only_the_active_assignment_of_this_studio_counts(studio, change):
    client, db = studio
    db.execute(f"UPDATE label_collaborators SET can_export=true, {change} WHERE id=5")
    assert "tab=export" not in client.get("/studio/winery/11").text


@pytest.mark.parametrize("can_export", [False, True])
@pytest.mark.parametrize("status", ["bozza", "attiva"])
def test_wine_pages_follow_the_same_permission(wine_site, monkeypatch, can_export, status):  # noqa: F811
    for statement in STATES["completo"][1]:
        wine_site.db.execute(statement)
    wine_site.db.execute("UPDATE qr_items SET status=%s WHERE id=61", (status,))
    wine_site.db.execute("""CREATE TEMP TABLE IF NOT EXISTS label_collaborators(
        wine_label_id int,collaborator_user_id int,can_view bool,can_export bool,active bool)""")
    wine_site.db.execute("INSERT INTO label_collaborators VALUES (91,3,true,%s,true)", (can_export,))
    monkeypatch.setattr(wine_hub_ui, "_studio_can_access_wine", lambda *a: True)
    wine_site.user.update({"id": 3, "role": "studio"})
    pages = ["/app/wine/71"] + (["/app/wine/71/complete"] if status == "attiva" else [])
    for path in pages:
        text = wine_site.get(path)
        assert ('href="/app/wine/71/export' in text) is can_export
        assert (ASK_WINERY in text) is not can_export
    wine_site.user.update({"id": 1, "role": "winery"})
    for path in pages:
        text = wine_site.get(path)
        assert 'href="/app/wine/71/export' in text and ASK_WINERY not in text


# ---------------------------------------------------------------- 3. chi lavora sulla nuova etichetta


def create_label(shop, **fields):  # noqa: F811
    with shop.client() as http:
        return http.post("/app/new-label/create", data={"wine_id": 1, "label_type": "back", **fields})


@pytest.fixture
def one_studio(labels):  # noqa: F811
    labels.conn.execute("DELETE FROM studio_clients WHERE studio_user_id=4")
    labels.user = dict(WINERY)
    return labels


@pytest.mark.parametrize("fields", [{"studio_work_mode": "self"}, {"studio_work_mode": "self", "assigned_studio_user_id": 0}, {}])
def test_winery_that_works_alone_does_not_get_a_studio(one_studio, fields):
    assert create_label(one_studio, **fields).status_code == 303
    assert label_state(one_studio) == (2, [])


@pytest.mark.parametrize("fields", [{"studio_work_mode": "self"}, {}])
def test_a_studio_left_in_the_menu_is_asked_about(one_studio, fields):
    answer = create_label(one_studio, assigned_studio_user_id=3, **fields)
    assert answer.status_code == 422 and "il lavoro è rimasto alla cantina" in answer.text
    assert label_state(one_studio) == (1, [])


def test_winery_can_still_choose_its_only_studio(one_studio):
    page = open_label_page(one_studio, 1).text
    assert "assegnata automaticamente" not in page
    assert "un solo studio collegato" in page and "solo se lo scegli" in page
    assert create_label(one_studio, studio_work_mode="connected", assigned_studio_user_id=3).status_code == 303
    assert label_state(one_studio) == (2, [(2, 3)])


@pytest.mark.parametrize("studio_id", [0, 99])
def test_a_studio_that_cannot_be_assigned_is_not_ignored(one_studio, studio_id):
    answer = create_label(one_studio, studio_work_mode="connected", assigned_studio_user_id=studio_id)
    assert answer.status_code == 422 and "Scegli lo studio" in answer.text
    assert label_state(one_studio) == (1, [])


# ---------------------------------------------------------------- 4. misura vera del QR


@pytest.mark.parametrize("key", [k for k, v in export_qr_ui.PRESETS.items() if v["fmt"] == "png"])
def test_png_has_the_size_written_in_its_name(key):
    preset = export_qr_ui.PRESETS[key]
    image = export_qr_ui._qr_img("https://example.test/e/ABCDEFGH", preset["size_mm"], preset["dpi"])
    assert f"{preset['size_mm']}mm" in preset["label"]
    assert abs(image.width / preset["dpi"] * 25.4 - preset["size_mm"]) < 0.2


def test_the_smallest_print_file_did_not_shrink():
    preset = export_qr_ui.PRESETS["label_std"]
    assert export_qr_ui._mm_to_px(preset["size_mm"], preset["dpi"]) == 260
    for tag, fmt, size_mm, dpi in export_qr_ui.ZIP_BUNDLE:
        if fmt == "png":
            assert tag == f"png_{size_mm}_{dpi}"
            assert abs(export_qr_ui._mm_to_px(size_mm, dpi) / dpi * 25.4 - size_mm) < 0.2


# ---------------------------------------------------------------- 5. cantina scelta dall'amministratore


@pytest.fixture
def context(shop, monkeypatch):  # noqa: F811
    shop.conn.execute("""ALTER TABLE users ADD admin_active_winery_id bigint;
        INSERT INTO users(id,email,role) VALUES (5,'admin@example.invalid','admin'),
                                                (6,'altro-admin@example.invalid','admin')""")
    monkeypatch.setattr(context_ui, "pg", auth_core.pg)
    shop.app = FastAPI()
    shop.app.include_router(context_ui.router)
    shop.events = []
    monkeypatch.setattr(context_ui, "write_audit_event", lambda **event: shop.events.append(event))
    shop.user = {"id": 5, "role": "admin", "email": "admin@example.invalid"}
    return shop


def send(context, path, *, token=True, **fields):
    if token:
        fields["csrf_token"] = csrf_core.csrf_token_for_request(Request({"type": "http", "headers": []}))
    with context.client() as http:
        return http.post(path, data=fields, headers={"origin": "http://testserver"})


def choices(context):
    return dict(context.conn.execute(
        "SELECT id,admin_active_winery_id FROM users WHERE admin_active_winery_id IS NOT NULL").fetchall())


def test_admin_sets_changes_and_clears_the_winery(context):
    assert send(context, "/app/set-winery", winery_id=9).status_code == 303
    assert choices(context) == {5: 9}
    assert send(context, "/app/set-winery", winery_id=10, next_url="/admin").headers["location"] == "/admin"
    assert choices(context) == {5: 10}
    assert send(context, "/app/clear-winery").status_code == 303
    assert choices(context) == {}
    assert [(e["action"], e["resource_id"], e["metadata"]["old_winery_id"], e["actor"]["id"]) for e in context.events] == [
        ("admin_winery_context_set", 9, None, 5), ("admin_winery_context_set", 10, 9, 5),
        ("admin_winery_context_cleared", None, 10, 5)]


def test_unknown_winery_is_refused(context):
    assert send(context, "/app/set-winery", winery_id=99).status_code == 403
    assert choices(context) == {} and context.events == []


@pytest.mark.parametrize("path", ["/app/set-winery", "/app/clear-winery"])
@pytest.mark.parametrize("wrong", [{}, {"csrf_token": "sbagliato"}])
def test_context_needs_the_csrf_token(context, path, wrong):
    context.conn.execute("UPDATE users SET admin_active_winery_id=10 WHERE id=5")
    assert send(context, path, token=False, winery_id=9, **wrong).status_code == 403
    assert choices(context) == {5: 10} and context.events == []


@pytest.mark.parametrize("person,winery_id,code", [
    ({"id": 1, "role": "winery"}, 9, 303), ({"id": 1, "role": "winery"}, 10, 403),
    ({"id": 3, "role": "studio"}, 9, 303), ({"id": 3, "role": "studio"}, 99, 403),
    ({"id": 3, "role": "collaborator"}, 9, 303), ({"id": 1, "role": "business"}, 9, 403),
])
def test_nobody_else_touches_the_admin_choice(context, person, winery_id, code):
    context.user = {**person, "email": "x@example.invalid"}
    assert send(context, "/app/set-winery", winery_id=winery_id).status_code == code
    assert send(context, "/app/clear-winery").status_code == (403 if person["role"] == "business" else 303)
    assert choices(context) == {} and context.events == []


def test_a_role_lost_in_the_meantime_is_checked_again(context):
    """Il ruolo letto dalla richiesta non basta: conta quello salvato al momento della scrittura."""
    context.conn.execute("UPDATE users SET role='winery' WHERE id=5")
    assert send(context, "/app/set-winery", winery_id=9).status_code == 403
    assert choices(context) == {} and context.events == []


def test_admin_pages_send_the_token(context):
    class Cursor:
        def execute(self, *a): pass
        def fetchone(self): return {"id": 9, "name": "Cantina", "n": 0}

    request = Request({"type": "http", "headers": []})
    card = admin_home_ui._active_winery_card(request, Cursor(), 9)
    assert csrf_core.csrf_input(request) in card


# ---------------------------------------------------------------- 6. messaggi


def test_wine_page_knows_the_assignment_message():
    assert wine_hub_ui._known_text(wine_hub_ui._NOTICES, "Studio assegnato") == "Studio o collaboratore assegnato all'etichetta"


def shown(code, detail):
    return error_pages._explain(code, detail)[1]


@pytest.mark.parametrize("code,detail", [
    (503, "Non è stato possibile salvare la bozza. Riprova."),
    (503, "Invio non riuscito. Riprova."),
    (409, "La bozza è cambiata. Riaprila e riprova."),
    (422, "L'indirizzo del QR della bozza non è disponibile."),
])
def test_clear_italian_messages_reach_the_person(code, detail):
    assert shown(code, detail) == detail


@pytest.mark.parametrize("code,detail", [
    (503, "Verifica webhook PayPal non disponibile"),
    (503, "Schema privacy non installato"),
    (503, "Configurazione di sicurezza incompleta."),
    (503, "connection to server at 10.0.0.5 failed. Riprova."),
    (503, "Tabella login_failures assente. Riprova."),
    (503, "Error: missing token. Riprova."),
    (503, "File /srv/app/dati.py assente. Riprova."),
    (503, {"detail": "Riprova."}),
    (500, "Non è stato possibile salvare la bozza. Riprova."),
    (502, "Invio non riuscito. Riprova."),
])
def test_server_details_stay_private(code, detail):
    assert shown(code, detail) == error_pages._FAILURE[1]
