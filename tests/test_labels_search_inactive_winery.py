"""Ricerca etichette con una cantina che non e' piu' attiva per chi la chiede."""
import pytest
from test_studio_privacy import ACTORS, site  # noqa: F401

NOTICE = "Cantina non attiva"
SECRETS = ("Cantina Riservata", "Vino Riservato", "altra@example.invalid")
EXTRA = """
UPDATE wineries SET name='Cantina Aperta' WHERE id=11;
UPDATE wineries SET name='Cantina Riservata' WHERE id=22;
INSERT INTO qr_items(id,slug) VALUES (64,'riservato');
INSERT INTO qr_wines(id,winery_id,qr_item_id,wine_name) VALUES (73,22,64,'Vino Riservato');
INSERT INTO wine_labels VALUES (94,73,22,64,'front','it',false,0,2,null,null);
CREATE TEMP TABLE invitation_grants(user_id int, scope_type text, scope_id bigint, active bool);
"""
# Le tracce che restano dopo una revoca, vedi collaboration_management e invitations.
TRACES = {
    "permesso tolto": "INSERT INTO studio_clients(studio_user_id,winery_id,can_view) VALUES ({uid},22,false)",
    "etichetta revocata": """INSERT INTO label_collaborators(wine_label_id,collaborator_user_id,can_view,active)
                             VALUES (94,{uid},false,false)""",
    "invito cantina": "INSERT INTO invitation_grants VALUES ({uid},'winery',22,false)",
    "invito vino": "INSERT INTO invitation_grants VALUES ({uid},'wine',73,false)",
    "invito etichetta": "INSERT INTO invitation_grants VALUES ({uid},'label',94,false)",
}


@pytest.fixture
def search(site):  # noqa: F811
    client, login, db = site
    db.execute(EXTRA)

    def get(actor, winery_id):
        login(*ACTORS[actor])
        return client.get("/app/labels/search", params={"winery_id": winery_id})

    return get, db


def assert_notice(response):
    assert response.status_code == 403
    assert response.headers["content-type"].startswith("text/html")
    assert NOTICE in response.text
    assert 'href="/app/labels/search"' in response.text
    for private in SECRETS:
        assert private not in response.text


@pytest.mark.parametrize("trace", TRACES)
@pytest.mark.parametrize("actor", ["studio", "collaboratore"])
def test_former_studio_gets_a_clear_page(search, trace, actor):
    get, db = search
    db.execute(TRACES[trace].format(uid=ACTORS[actor][0]))
    response = get(actor, 22)
    assert_notice(response)
    # Puo' continuare con una cantina ancora attiva, mai con quella chiusa.
    assert "value='11'" in response.text and "Cantina Aperta" in response.text
    assert "value='22'" not in response.text


def test_former_studio_without_other_wineries(search):
    get, db = search
    db.execute(TRACES["etichetta revocata"].format(uid=3))
    db.execute("DELETE FROM studio_clients WHERE studio_user_id=3")
    response = get("studio", 22)
    assert_notice(response)
    assert "<select" not in response.text


def test_works_without_the_invitation_grants_table(search):
    get, db = search
    db.execute("DROP TABLE invitation_grants")
    db.execute(TRACES["permesso tolto"].format(uid=3))
    assert_notice(get("studio", 22))


@pytest.mark.parametrize("actor", ["cantina", "studio", "collaboratore"])
def test_foreign_winery_stays_refused_and_indistinguishable(search, actor):
    get, db = search
    # La storia di un altro studio non deve contare.
    for trace in TRACES.values():
        db.execute(trace.format(uid=6))
    foreign, missing = get(actor, 22), get(actor, 999999)
    assert foreign.status_code == missing.status_code == 403
    assert foreign.content == missing.content
    assert NOTICE not in foreign.text
    for private in SECRETS:
        assert private not in foreign.text


def test_owner_gets_no_notice_from_studio_history(search):
    get, db = search
    for trace in TRACES.values():
        db.execute(trace.format(uid=1))
    assert NOTICE not in get("cantina", 22).text


def test_admin_is_told_to_change_active_winery(search):
    get, _ = search
    response = get("admin", 22)
    assert_notice(response)
    assert 'href="/admin"' in response.text
    missing = get("admin", 999999)
    assert missing.status_code == 403 and NOTICE not in missing.text


@pytest.mark.parametrize("actor", ["cantina", "studio", "admin"])
def test_active_winery_still_opens(search, actor):
    get, _ = search
    response = get(actor, 11)
    assert response.status_code == 200
    assert NOTICE not in response.text and "/app/wine/71" in response.text
