"""Scheda del vino, scheda dell'etichetta e pagina degli accessi: parole semplici, giuste per chi legge."""
import re
from contextlib import nullcontext
from types import SimpleNamespace

import pytest

from qrfacile_app import collaboration_management_ui, wine_hub_ui
from qrfacile_app.collaboration_access_ui import _access_html
from tests.test_g5_testi_studio import SOLO_STUDIO, words
from tests.test_studio_privacy import ACTORS, site  # noqa: F401 - fixture condivisa
from tests.test_ux_controllo_pubblicazione import site as wine_site  # noqa: F401 - fixture condivisa

RAW = re.compile(r"\b(?:view|edit|media|export|publish|front|back|slug|admin)\b|=true|=false", re.I)
ALL = {"can_view": True, "can_edit": True, "can_media": True, "can_export": True}
STUDIOS = [{"studio_user_id": 4, "studio_name": "Ada", "can_edit": True}, {"studio_user_id": 5, "studio_name": "Bea", "can_edit": False}]


def access(role="winery", **assigned):
    label = {"label_id": 9, "label_type": "front", "language": "it"}
    if assigned:
        label.update(collaboration_id=1, collaborator_user_id=4, studio_name="Ada", **assigned)
    return words(_access_html(7, {"labels": [label], "studios": STUDIOS}, role))


# ---------------------------------------------------------------- permessi in italiano


@pytest.mark.parametrize("role", ["winery", "admin", "studio"])
def test_access_page_says_the_permissions_in_plain_words(role):
    text = access(role, **ALL)
    assert "può guardare, può modificare, può gestire le immagini, può scaricare il QR" in text
    assert "Fronte" in text and "Lingua: italiano" in text and not RAW.search(text)


def test_access_page_shows_only_the_permissions_really_given():
    text = access(**{**ALL, "can_edit": False, "can_media": False, "can_export": False})
    who = text.split("Assegnata a: Ada", 2)[2].split("Studi e collaboratori non possono", 1)[0]
    assert who.strip() == "può solo guardare"
    assert "nessun permesso" in access(can_view=False)


def test_the_list_says_who_can_only_look():
    text = access()
    assert "Ada · può modificare" in text and "Bea · può solo guardare" in text


@pytest.mark.parametrize("role,said", [
    ("winery", "apri «Altre opzioni» e premi «+ Etichetta»"), ("admin", "apri «Altre opzioni» e premi «+ Etichetta»"),
    ("studio", "Nessuna etichetta di questo vino è assegnata a te. Per lavorarci chiedi alla cantina."),
])
def test_access_page_without_labels_says_what_to_do(role, said):
    assert said in words(_access_html(7, {"labels": [], "studios": []}, role))


@pytest.mark.integration
@pytest.mark.parametrize("actor", list(ACTORS))
def test_label_page_has_no_technical_words(site, actor):  # noqa: F811
    client, login, db = site
    db.execute("UPDATE wine_labels SET public_enabled=true WHERE id=91")
    login(*ACTORS[actor])
    html = client.get("/app/label/91").text
    text = words(html[html.index("Etichetta #91"):])
    assert "può guardare, può modificare, può gestire le immagini" in text and "può scaricare il QR" not in text
    assert "Codice pagina: synthetic" in text and "Apri pagina pubblica" in text
    assert "La pubblicazione la fa sempre la cantina o l’amministratore." in text
    assert not RAW.search(text)


@pytest.mark.integration
@pytest.mark.parametrize("actor", ["cantina", "admin"])
def test_pending_invitation_can_be_for_both(site, actor):  # noqa: F811
    client, login, db = site
    db.execute("DELETE FROM label_collaborators")
    login(*ACTORS[actor])
    text = words(client.get("/app/label/91").text)
    assert "Invito in attesa" in text and "Lo studio o il collaboratore apparirà qui" in text
    assert not SOLO_STUDIO.search(text)


# ---------------------------------------------------------------- scheda del vino


def section(management, role="winery", labels=2, **more):
    return words(wine_hub_ui._management_section([{"label_id": n} for n in range(labels)], management, role, 7, [], **more))


def test_two_people_on_the_same_lot_are_not_called_studios():
    text = section({0: {"assigned": "Ada", "active_studio_user_id": 4}, 1: {"assigned": "Bea", "active_studio_user_id": 5}})
    assert "Etichette affidate a persone diverse: Ada, Bea" in text and "Studi diversi" not in text


def test_a_lot_only_partly_assigned_is_not_given_to_many():
    text = section({0: {"assigned": "Ada", "active_studio_user_id": 4}, 1: {"assigned": "", "active_studio_user_id": 0}})
    assert "Solo alcune etichette sono affidate a: Ada" in text and "persone diverse" not in text


@pytest.mark.parametrize("role", ["studio", "winery"])
def test_who_cannot_choose_is_not_asked_to_choose(role):
    text = section({}, role)
    assert ("Scegli chi lavora" in text) is (role == "winery")
    assert ("Chi lavora su questo lotto lo decide la cantina" in text) is (role == "studio")


@pytest.mark.parametrize("can_add", [True, False])
def test_lot_without_labels_says_how_to_add_one_only_if_allowed(can_add):
    text = section({}, "winery" if can_add else "studio", 0, can_add=can_add)
    assert "Questo lotto non ha ancora etichette" in text
    assert ("Premi «+ Etichetta»" in text) is can_add


def test_label_row_speaks_italian():
    row = {"label_id": 9, "label_type": "back", "language": "it", "lot_override": "L1", "public_enabled": True, "label_slug": "x"}
    text = words(wine_hub_ui._label_row(row))
    assert "Retro · Lingua: italiano · Lotto: L1" in text and "Vedi etichetta pubblica" in text and not RAW.search(text)


@pytest.mark.parametrize("sent,shown", [
    ("Studio assegnato", "Studio o collaboratore assegnato all'etichetta"),
    ("Gestione interna attivata", "Fatto: ora se ne occupa direttamente la cantina."),
])
def test_old_sentences_are_shown_with_the_new_words(sent, shown):
    assert wine_hub_ui._known_text(wine_hub_ui._NOTICES, sent) == shown
    assert wine_hub_ui._known_text(wine_hub_ui._NOTICES, shown) == shown


@pytest.mark.parametrize("sent", ["Studio non collegato alla cantina", "Scelta gestione non valida", "Studio o collaboratore non valido"])
def test_errors_say_how_to_go_on(sent):
    shown = wine_hub_ui._known_text(wine_hub_ui._ERRORS, sent)
    assert shown != sent and re.search("Scegli|Invita", shown)


@pytest.mark.integration
@pytest.mark.parametrize("value,said", [("sconosciuta", "Scelta non valida"), ("studio:0", "Scelta non valida"),
                                        ("studio:77", "non è collegato alla cantina")])
def test_a_refused_choice_is_explained_on_the_wine_page(wine_site, value, said):  # noqa: F811
    wine_site.db.execute("""CREATE TEMP TABLE label_collaborators(
        wine_label_id int,collaborator_user_id int,can_view bool,active bool)""")
    answer = wine_site.client.post("/app/wine/71/management/set", data={"management_value": value})
    assert answer.status_code == 303
    assert said in words(wine_site.get(answer.headers["location"].split("#")[0]))


@pytest.mark.integration
def test_admin_with_another_winery_reads_what_to_press(wine_site):  # noqa: F811
    wine_site.user.update({"id": 5, "role": "admin"})
    for answer in (wine_site.client.get("/app/wine/71"),
                   wine_site.client.post("/app/wine/71/management/set", data={"management_value": "self"})):
        assert answer.status_code == 403 and "«Imposta contesto»" in answer.text


# ---------------------------------------------------------------- la frase parte giusta e arriva a schermo


@pytest.mark.parametrize("value,said", [("studio:4", "Studio o collaboratore assegnato all'etichetta"),
                                        ("self", "Fatto: ora se ne occupa direttamente la cantina.")])
def test_label_choice_sends_a_sentence_the_wine_page_knows(monkeypatch, value, said):
    from urllib.parse import parse_qs, urlsplit

    result = {"label": {"wine_id": 7, "winery_id": 10}, "collaboration": {}, "old_studio": None, "new_studio": None, "deactivated": 1}
    ui = collaboration_management_ui
    monkeypatch.setattr(ui, "require_csrf_or_same_origin", lambda *a: None)
    monkeypatch.setattr(ui, "require_any_role", lambda *a: {"id": 1, "role": "winery"})
    monkeypatch.setattr(ui, "write_audit_event", lambda **k: None)
    monkeypatch.setattr(ui, "assign_studio_to_label", lambda **k: result)
    monkeypatch.setattr(ui, "clear_label_collaboration", lambda **k: result)
    empty = SimpleNamespace(execute=lambda *a: None, fetchone=lambda: {"found": False}, fetchall=lambda: [])
    monkeypatch.setattr(ui, "pg", lambda: nullcontext(SimpleNamespace(cursor=lambda **k: nullcontext(empty))), raising=False)
    answer = ui.safe_label_management_set(None, 9, management_value=value, return_to="/app/wine/7", csrf_token="")
    sent = parse_qs(urlsplit(answer.headers["location"]).query)["msg"][0]
    assert sent == said == wine_hub_ui._known_text(wine_hub_ui._NOTICES, sent)


@pytest.mark.integration
@pytest.mark.parametrize("actor", list(ACTORS))
def test_label_access_page_says_the_permissions_in_plain_words(site, actor):  # noqa: F811
    client, login, db = site
    login(*ACTORS[actor])
    response = client.get("/app/label/91/acl")
    assert response.status_code == 200
    assert "=true" not in response.text and "=false" not in response.text
    assert "può guardare" in response.text or "può solo guardare" in response.text
