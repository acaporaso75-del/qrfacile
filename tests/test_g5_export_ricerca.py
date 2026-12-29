"""Pulsanti della ricerca etichette per il PDF e lo ZIP, e indicazione per le etichette oltre il massimo (PostgreSQL)."""
from __future__ import annotations

import html
import io
import re
import zipfile
from urllib.parse import urlsplit

import pytest
from test_print_send_and_files import ADMIN, OWNER, STUDIO, area, mailbox, two_wines  # noqa: F401 - fixture condivise

from qrfacile_app import bulk_tools, labels_search

pytestmark = pytest.mark.integration
SEARCH, PRINT, ZIP = "/app/labels/search", "/app/labels/printpack.pdf", "/app/labels/export-zip"
COLLABORATOR = (3, "collaborator")
NOTE = "LEGGIMI-QR-saltati.txt"
ADVICE = "scrivi il nome del vino o il lotto e scarica di nuovo lo ZIP"


@pytest.fixture
def labels(area, two_wines):  # noqa: F811
    area.db.execute("CREATE TABLE studios(user_id bigint, company_name text)")
    return area


def buttons(area, **search):  # noqa: F811
    """Indirizzi dei due pulsanti, per testo."""
    answer = area.client.get(SEARCH, params=search)
    assert answer.status_code == 200
    found = re.findall(r'<a class="btn[^"]*" href="(/app/labels/(?:printpack\.pdf|export-zip)[^"]*)">([^<]+)</a>', answer.text)
    return {text: html.unescape(link) for link, text in found}, answer.text


def ids(link):
    return [int(n) for n in re.search(r"[?&]ids=([\d,]+)", link)[1].split(",")]


def zip_files(response):
    assert response.status_code == 200
    with zipfile.ZipFile(io.BytesIO(response.content)) as files:
        return {name: files.read(name) for name in files.namelist()}


@pytest.mark.parametrize("actor", [OWNER, STUDIO, COLLABORATOR, ADMIN], ids=["cantina", "studio", "collaboratore", "admin"])
def test_the_two_buttons_follow_the_current_search(labels, actor):
    labels.actor.value = actor
    links, _ = buttons(labels)
    assert set(links) == {"Prepara il PDF di stampa", "Scarica lo ZIP dei QR"}
    assert links["Prepara il PDF di stampa"].startswith(PRINT) and links["Scarica lo ZIP dei QR"].startswith(ZIP)
    assert all(set(ids(link)) == {91, 992} for link in links.values())
    links, _ = buttons(labels, q="bianco")
    assert all(ids(link) == [992] for link in links.values())
    assert set(zip_files(labels.client.get(links["Scarica lo ZIP dei QR"]))) == {"Bianco_992.png"}
    assert labels.client.get(links["Prepara il PDF di stampa"]).headers["content-type"] == "application/pdf"


@pytest.mark.parametrize("actor", [STUDIO, COLLABORATOR], ids=["studio", "collaboratore"])
def test_no_button_without_the_permission_to_download(labels, actor):
    labels.actor.value = actor
    labels.db.execute("UPDATE label_collaborators SET can_export=false WHERE wine_label_id=992")
    assert buttons(labels, q="bianco")[0] == {}
    links, page = buttons(labels)
    assert "Etichette scaricabili: 1 su 2" in page and "chiedi il permesso alla cantina" in page
    # Quelle scaricabili vengono prima: il massimo dello ZIP non le lascia mai fuori per le altre.
    assert ids(links["Scarica lo ZIP dei QR"]) == [91, 992]
    assert set(zip_files(labels.client.get(links["Scarica lo ZIP dei QR"]))) == {"Rosso_91.png", NOTE}
    warning = labels.client.get(links["Prepara il PDF di stampa"])
    assert "Etichette che puoi vedere ma non scaricare: 1" in warning.text and "QR nel PDF: 1" in warning.text
    labels.db.execute("UPDATE label_collaborators SET can_export=false")
    links, page = buttons(labels)
    assert links == {} and "Nessun QR da scaricare in questi risultati." in page and "chiedi il permesso alla cantina" in page


def test_no_button_without_a_downloadable_result(labels):
    links, page = buttons(labels, q="nome che non esiste")
    assert links == {} and "Nessun QR da scaricare" not in page
    labels.db.execute("UPDATE wine_labels SET qr_item_id=NULL")
    links, page = buttons(labels)
    assert links == {} and "Etichette senza un QR collegato a una pagina: 2." in page


@pytest.fixture
def other_winery(labels):
    labels.db.execute("""
        INSERT INTO qr_items(id,owner_user_id,winery_id,qr_type,status,slug) VALUES (903,2,22,'cantina','attiva','altrui');
        INSERT INTO qr_wines(id,qr_item_id,winery_id,wine_name) VALUES (73,903,22,'Altrui');
        INSERT INTO wine_labels(id,wine_id,winery_id,qr_item_id,label_type,language,active,public_enabled)
            VALUES (993,73,22,903,'back','it',true,true)""")
    return labels


def test_the_chosen_labels_never_widen_what_the_pdf_contains(other_winery):
    labels = other_winery
    labels.db.execute("UPDATE label_collaborators SET can_export=false WHERE wine_label_id=992")
    for actor, refused in ((OWNER, (993,)), (STUDIO, (992, 993))):
        labels.actor.value = actor
        for number in refused:
            assert labels.client.get(f"{PRINT}?ids={number}&avviso_letto=1").status_code == 404
    for wrong in ("abc", ",", "91;992"):
        assert labels.client.get(PRINT, params={"ids": wrong}).status_code == 400


def test_the_zip_says_how_to_get_the_labels_over_the_maximum(labels):
    # Etichette con un lotto proprio e il QR del vino: non sono quelle create dalla copia dei lotti.
    labels.db.execute("""INSERT INTO wine_labels(id,wine_id,winery_id,qr_item_id,label_type,language,lot_override,active,public_enabled,updated_at)
                         SELECT 10000+n,72,11,902,'back','it','SERIE-'||n,true,true,1000-n FROM generate_series(1,101) AS n;
                         UPDATE wine_labels SET updated_at=0 WHERE id<1000""")
    links, page = buttons(labels, q="serie")
    assert "Etichette scaricabili: 101 su 101" in page and "al massimo 100 etichette" in page
    files = zip_files(labels.client.get(links["Scarica lo ZIP dei QR"]))
    note = files[NOTE].decode("utf-8")
    assert len(files) == 101 and "Etichette oltre il massimo di 100 per file: 1" in note and ADVICE in note
    assert "Bianco_10101.png" not in files
    # L'indicazione funziona: con il lotto si arriva proprio all'etichetta rimasta fuori.
    links, _ = buttons(labels, q="SERIE-101")
    assert set(zip_files(labels.client.get(links["Scarica lo ZIP dei QR"]))) == {"Bianco_10101.png"}


def test_no_advice_when_every_label_is_in_the_zip(labels):
    labels.db.execute("UPDATE wine_labels SET qr_item_id=NULL WHERE id=992")
    note = zip_files(labels.client.get(f"{ZIP}?ids=91,992"))[NOTE].decode("utf-8")
    assert "Etichette senza QR: 1" in note and ADVICE not in note


# ---------------------------------------------------------------- numeri scelti nell'indirizzo

FILES = [PRINT + "?avviso_letto=1&ids=", ZIP + "?ids="]
HUGE = 10 ** 30


@pytest.fixture
def printed(other_winery, monkeypatch):
    """Percorsi dei QR messi davvero nel file, uno per ogni QR."""
    seen = []
    for module, name in ((bulk_tools, "_qr_png_bytes"), (labels_search, "_qr_png")):
        draw = getattr(module, name)
        monkeypatch.setattr(module, name, lambda url, draw=draw: seen.append(urlsplit(url).path) or draw(url))
    return seen


@pytest.mark.parametrize("path", FILES, ids=["pdf", "zip"])
@pytest.mark.parametrize("actor", [OWNER, STUDIO, COLLABORATOR], ids=["cantina", "studio", "collaboratore"])
@pytest.mark.parametrize("chosen", ["91,993", "91,91,91", f"91,{HUGE}", f"{HUGE},91,-{HUGE}"], ids=["altrui", "ripetuti", "enorme", "enormi"])
def test_only_the_own_label_is_printed_once(other_winery, printed, path, actor, chosen):
    other_winery.actor.value = actor
    assert other_winery.client.get(path + chosen).status_code == 200
    assert printed == ["/e/originale"]


@pytest.mark.parametrize("path", FILES, ids=["pdf", "zip"])
@pytest.mark.parametrize("actor", [STUDIO, COLLABORATOR], ids=["studio", "collaboratore"])
def test_download_without_view_leaves_the_label_out(other_winery, printed, path, actor):
    other_winery.actor.value = actor
    other_winery.db.execute("UPDATE label_collaborators SET can_view=false, can_export=true WHERE wine_label_id=992")
    assert other_winery.client.get(path + "91,992").status_code == 200
    assert printed == ["/e/originale"]
    hidden, missing = (other_winery.client.get(f"{path}{number}") for number in (992, 777))
    assert hidden.status_code == missing.status_code == 404 and hidden.json() == missing.json()


@pytest.mark.parametrize("path", FILES, ids=["pdf", "zip"])
@pytest.mark.parametrize("actor", [OWNER, STUDIO, COLLABORATOR], ids=["cantina", "studio", "collaboratore"])
def test_same_answer_for_labels_of_others_and_missing_ones(other_winery, path, actor):
    other_winery.actor.value = actor
    answers = [other_winery.client.get(f"{path}{number}") for number in (993, 777, HUGE)]
    assert [a.status_code for a in answers] == [404] * 3
    assert answers[0].json() == answers[1].json() == answers[2].json()
