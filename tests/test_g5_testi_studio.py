"""Le pagine chiamano «collaboratore» chi lo è e parlano di «studi e collaboratori» quando possono essere entrambi."""
import re
from html import unescape

import pytest

from qrfacile_app import context_ui, label_history_ui, winery_settings_ui
from qrfacile_app.collaboration_access_ui import _access_html
from tests.test_g4_admin_avvisi import pages  # noqa: F401 - fixture condivisa
from tests.test_studio_privacy import site  # noqa: F401 - fixture condivisa

SOLO_STUDIO = re.compile(r"studio grafico|studi grafici|\b(?:tuo|questo|uno|lo|allo|dallo|nessuno) studio\b(?! o )", re.I)


def words(html):
    html = re.sub(r"<(style|script|aside)\b.*?</\1>", " ", html, flags=re.S)
    return " ".join(unescape(re.sub(r"<[^>]+>", " ", html)).split())


# ---------------------------------------------------------------- chi legge è il collaboratore


@pytest.mark.integration
def test_label_page_speaks_to_the_collaborator(site):  # noqa: F811
    client, login, _ = site
    login(4, "collaborator")
    text = words(client.get("/app/label/91").text)
    assert "Accesso collaboratore" in text and "Stai lavorando come collaboratore" in text
    assert "Questa etichetta è assegnata a te." in text
    login(3, "studio")
    text = words(client.get("/app/label/91").text)
    assert "Accesso Studio Grafico" in text and "assegnata al tuo studio" in text


@pytest.mark.integration
@pytest.mark.parametrize("uid,role,shown", [(3, "studio", "ruolo: studio o collaboratore"), (4, "collaborator", "ruolo: collaboratore")])
def test_assignment_page_says_the_real_role(site, uid, role, shown):  # noqa: F811
    client, login, _ = site
    login(uid, role)
    text = words(client.get("/app/label/91/acl").text)
    assert shown in text and "Il tuo accesso" in text
    assert not SOLO_STUDIO.search(text)


@pytest.mark.integration
def test_studio_area_speaks_to_the_collaborator(pages):  # noqa: F811
    pages.login("collaborator")
    text = words(pages.client.get("/studio").text)
    # Il menu laterale non è di questa pagina.
    page = text[text.index("Le cantine con cui lavori") - 60:]
    assert "Collaboratore Area Studio" in page and not SOLO_STUDIO.search(page)
    pages.login("studio")
    assert "Studio grafico Area Studio" in words(pages.client.get("/studio").text)


# ---------------------------------------------------------------- chi legge è la cantina


@pytest.mark.integration
@pytest.mark.parametrize("path", ["/app/label/91", "/app/label/91/acl", "/app/label/93/acl"])
def test_the_winery_reads_studios_and_collaborators(site, path):  # noqa: F811
    client, login, _ = site
    login(1, "winery")
    text = words(client.get(path).text)
    assert re.search("studio o collaboratore", text, re.I)
    assert not SOLO_STUDIO.search(text) and "studio_clients" not in text


def access(assigned, studios=({"studio_user_id": 4, "studio_name": "Ada", "can_edit": True},)):
    label = {"label_id": 9, "label_type": "front", "language": "it"}
    if assigned:
        label.update(collaboration_id=1, collaborator_user_id=4, studio_name="Ada", can_view=True)
    return words(_access_html(7, {"labels": [label], "studios": list(studios)}, "winery"))


@pytest.mark.parametrize("assigned,button", [(False, "Assegna a studio o collaboratore"), (True, "Cambia studio o collaboratore")])
def test_access_center_covers_both(assigned, button):
    text = access(assigned)
    assert button in text and "Studi e collaboratori non possono pubblicare" in text
    assert ("Assegnata a: Ada" in text) is assigned
    assert not SOLO_STUDIO.search(text)


ROW = {"id": 1, "can_view": True, "can_edit": True, "can_create": False, "created_at": 1,
       "studio_email": "ada@example.invalid", "company_name": "", "winery_name": "Prova"}


@pytest.mark.parametrize("kind,title,what", [
    ("collaborator", "Collaboratore collegato", "Cosa può fare il collaboratore"),
    ("studio", "Studio collegato", "Cosa può fare lo studio"),
    ("", "Studio o collaboratore collegato", "Cosa può fare lo studio o collaboratore"),
])
def test_settings_card_names_the_person(kind, title, what):
    text = words(winery_settings_ui._row_card({**ROW, "kind": kind}, ""))
    assert title in text and what in text


@pytest.mark.parametrize("kinds,title", [
    ([], "Nessuno studio o collaboratore collegato"), (["studio"], "Studio collegato"), (["collaborator"], "Collaboratore collegato"),
    ([""], "Studio o collaboratore collegato"), (["studio", "studio"], "Studi collegati"),
    (["collaborator", "collaborator"], "Collaboratori collegati"), (["collaborator", "studio"], "Studi e collaboratori collegati"),
    (["", ""], "Studi e collaboratori collegati"),
])
def test_settings_title_follows_who_is_connected(kinds, title):
    assert winery_settings_ui._linked_title([{"kind": kind} for kind in kinds]) == title


def test_the_history_does_not_give_the_same_person_another_name():
    assert label_history_ui._ROLE_NAMES["studio"] == "studio o collaboratore"
    assert label_history_ui._ROLE_NAMES["collaborator"] == "collaboratore"


# ---------------------------------------------------------------- dove andare


@pytest.mark.integration
@pytest.mark.parametrize("uid,role,offered", [(1, "winery", True), (5, "admin", False)])
def test_without_connections_the_page_says_where_to_invite(site, uid, role, offered):  # noqa: F811
    client, login, conn = site
    conn.execute("DELETE FROM studio_clients")
    login(uid, role)
    html = client.get("/app/label/91/acl").text
    assert ("href=\"/app/invitations\"" in html) is offered
    assert ("Per un collaboratore interno usa il Centro inviti" in words(html)) is offered
    assert ("L’invito lo manda la cantina" in words(html)) is not offered


@pytest.mark.integration
@pytest.mark.parametrize("winery", [None, 22])
def test_admin_reads_how_to_choose_the_winery(site, winery):  # noqa: F811
    client, login, conn = site
    conn.execute("UPDATE users SET admin_active_winery_id=%s WHERE id=5", (winery,))
    login(5, "admin")
    answer = client.get("/app/label/91")
    assert answer.status_code == 403
    assert "/admin" in answer.json()["detail"] and "«Imposta contesto»" in answer.json()["detail"]


def test_context_error_tells_the_admin_what_to_press():
    assert "/admin" in context_ui.ADMIN_CHOOSE and "«Imposta contesto»" in context_ui.ADMIN_CHOOSE
