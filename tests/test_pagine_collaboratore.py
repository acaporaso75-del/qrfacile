"""Pagine di chi lavora per una cantina: vino senza etichette, doppio clic su «Crea etichetta», «Nuovo lotto»."""
import re
from concurrent.futures import ThreadPoolExecutor
from html import unescape
from threading import Barrier

import pytest
from test_studio_privacy import site as studio_site  # noqa: F401 - fixture condivisa
from test_ux_controllo_pubblicazione import site as wine_site  # noqa: F401 - fixture condivisa
from test_ux_nuovo_lotto import (  # noqa: F401 - fixture condivise
    OTHER_STUDIO, STUDIO, WINERY, assign, label_state, labels, open_label_page, path, shop,
)

from qrfacile_app import wine_compliance_advisor_ui, wine_compliance_engine_ui
from qrfacile_app.collaboration_access_ui import _access_html
from qrfacile_app.services import collaboration_access

REQUIRE_WINE_ACCESS = collaboration_access.require_wine_access

# ---------------------------------------------------------------- vino senza etichette

WINE_PAGES = ["/app/wine/72", "/app/wine/72/review", "/app/wine/72/complete", "/app/wine/72/compliance-report",
              "/app/wine/72/compliance-advisor", "/api/wines/72/compliance-report"]
CREATOR, NO_CREATE = {"id": 3, "role": "studio"}, {"id": 4, "role": "studio"}


@pytest.fixture
def new_wine(wine_site, monkeypatch):  # noqa: F811
    """Il vino 72 della cantina 11 non ha etichette. Lo studio 3 può creare, il 4 no, il 6 non è collegato."""
    # La fixture condivisa spegne i controlli di accesso: qui servono quelli veri.
    for mod in (collaboration_access, wine_compliance_engine_ui):
        monkeypatch.setattr(mod, "require_wine_access", REQUIRE_WINE_ACCESS)
    for mod in (wine_compliance_engine_ui, wine_compliance_advisor_ui):
        monkeypatch.setattr(mod, "require_any_role", lambda *a, **k: wine_site.user)
    wine_site.db.execute("""
        CREATE TEMP TABLE label_collaborators(wine_label_id int,collaborator_user_id int,can_view bool,can_edit bool,
                                              can_media bool,can_export bool,active bool);
        INSERT INTO qr_items(id,slug) VALUES (63,'nuovo');
        INSERT INTO qr_wines(id,winery_id,qr_item_id,wine_name) VALUES (72,11,63,'Vino Nuovo');
    """)

    def codes(**user):
        wine_site.user.update(user)
        return {page: wine_site.client.get(page).status_code for page in WINE_PAGES}

    wine_site.codes = codes
    return wine_site


def every(code):
    return dict.fromkeys(WINE_PAGES, code)


def test_who_may_create_opens_every_page_of_a_wine_without_labels(new_wine):
    assert new_wine.codes(**CREATOR) == every(200)
    assert new_wine.codes(id=1, role="winery") == every(200)


@pytest.mark.parametrize("user", [NO_CREATE, {"id": 6, "role": "studio"}, {"id": 2, "role": "winery"}],
                         ids=["senza permesso di creare", "non collegato", "altra cantina"])
def test_a_wine_without_labels_stays_closed_to_the_others(new_wine, user):
    assert new_wine.codes(**user) == every(403)


def test_from_the_first_label_only_the_assignment_counts(new_wine):
    new_wine.db.execute("INSERT INTO wine_labels VALUES (92,72,11,63,'front','it',false,0,1,null,null)")
    assert new_wine.codes(**CREATOR) == every(403)
    new_wine.db.execute("INSERT INTO label_collaborators VALUES (92,3,true,false,false,false,true)")
    assert new_wine.codes(**CREATOR) == every(200)
    new_wine.db.execute("UPDATE label_collaborators SET active=false")
    assert new_wine.codes(**CREATOR) == every(403)


# ---------------------------------------------------------------- doppio clic su «Crea etichetta»


def label_form(shop, wine_id=2, **changes):  # noqa: F811
    """I campi che il browser invia da una pagina appena aperta."""
    html = open_label_page(shop, wine_id).text
    form = re.search(r'<form[^>]*action="/app/new-label/create"[^>]*>(.*?)</form>', html, re.S)[1]
    hidden = {re.search(r'name="([^"]+)"', tag)[1]: unescape(re.search(r'value="([^"]*)"', tag)[1])
              for tag in re.findall(r'<input\b[^>]*type="hidden"[^>]*>', form)}
    return {"wine_id": str(wine_id), "label_type": "front", "language": "it", "title_override": "", **hidden, **changes}


def send(shop, fields):  # noqa: F811
    with shop.client() as http:
        return http.post("/app/new-label/create", data=fields)


@pytest.mark.parametrize("person", [STUDIO, WINERY], ids=["studio", "cantina"])
@pytest.mark.parametrize("together", [True, False], ids=["insieme", "uno dopo l'altro"])
def test_the_same_form_sent_twice_creates_one_label(labels, person, together):  # noqa: F811
    labels.user = dict(person)
    fields, start = label_form(labels), Barrier(2 if together else 1)

    def click(_):
        start.wait(10)
        return send(labels, fields)

    with ThreadPoolExecutor(2 if together else 1) as pool:
        answers = list(pool.map(click, range(2)))
    assert [a.status_code for a in answers] == [303, 303]
    assert {path(a) for a in answers} == {"/app/label/2"}
    assert label_state(labels) == (2, [(2, 3)] if person is STUDIO else [])


def test_other_data_or_a_page_opened_again_create_another_label(labels):  # noqa: F811
    fields = label_form(labels)
    for form in (fields, {**fields, "label_type": "back"}, label_form(labels), {**fields, "label_type": "back"}):
        assert send(labels, form).status_code == 303
    assert label_state(labels)[0] == 4  # one was already there; the last form is a repetition


def test_a_label_removed_meanwhile_can_be_created_again(labels):  # noqa: F811
    labels.user = dict(WINERY)
    fields = label_form(labels)
    send(labels, fields)
    labels.conn.execute("DELETE FROM wine_labels WHERE id=2")
    assert path(send(labels, fields)) == "/app/label/3"


def test_repeating_a_form_does_not_skip_the_access_check(labels):  # noqa: F811
    fields = label_form(labels)
    assert send(labels, fields).status_code == 303
    labels.user = dict(OTHER_STUDIO)
    assert send(labels, fields).status_code == 403
    labels.user = dict(STUDIO)
    labels.conn.execute("UPDATE label_collaborators SET active=FALSE")
    assert send(labels, fields).status_code == 403
    assert label_state(labels) == (2, [])


def test_the_marks_keep_what_the_qr_already_stores(labels):  # noqa: F811
    labels.conn.execute("""UPDATE qr_items SET payload='{"creation":"lotto"}' WHERE id=2""")
    send(labels, label_form(labels))
    send(labels, label_form(labels))
    (payload,), = labels.conn.execute("SELECT payload FROM qr_items WHERE id=2").fetchall()
    assert payload["creation"] == "lotto" and sorted(payload["label_creations"].values()) == [2, 3]


def test_an_invalid_form_key_creates_nothing(labels):  # noqa: F811
    assert send(labels, label_form(labels, creation_key="x")).status_code == 422
    assert label_state(labels) == (1, [])


# ---------------------------------------------------------------- «Nuovo lotto» nella dashboard

LINK = re.compile(r'<a class="btn[^"]*" href="/app/new-wine">Nuovo lotto</a>')
OFF = re.compile(r'<span class="btn[^"]*" aria-disabled="true"[^>]*>Nuovo lotto</span>')
MAKE_WINE, ASK = "Crea prima una <b>etichetta/prodotto</b>", "Per creare un lotto chiedi alla cantina il permesso di creare."


def dashboard(studio_site, uid, role):  # noqa: F811
    client, login, _ = studio_site
    login(uid, role)
    text = client.get("/app/dashboard").text
    return bool(LINK.search(text)), bool(OFF.search(text)), MAKE_WINE in text, ASK in text


def test_new_lot_follows_the_wines_of_the_wineries_where_one_may_create(studio_site):  # noqa: F811
    db = studio_site[2]
    assert dashboard(studio_site, 3, "studio") == (True, False, False, False)
    assert dashboard(studio_site, 4, "collaborator") == (False, True, False, True)
    db.execute("UPDATE studio_clients SET can_create=true WHERE studio_user_id=4")
    assert dashboard(studio_site, 4, "collaborator") == (True, False, False, False)
    # I vini di una cantina non collegata non contano.
    db.execute("UPDATE wines_master SET winery_id=22")
    assert dashboard(studio_site, 4, "collaborator") == (False, True, True, False)


# ---------------------------------------------------------------- link verso pagine vietate


@pytest.mark.parametrize("role,offered", [("winery", True), ("admin", True), ("studio", False)])
def test_access_center_offers_the_studios_page_only_to_who_can_open_it(role, offered):
    html = _access_html(71, {"labels": [], "studios": []}, role)
    assert ("href='/app/winery/settings'" in html) is offered
    assert "href='/app/wine/71'" in html
