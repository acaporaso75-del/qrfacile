"""Testi delle pagine di stampa, etichetta pubblica e biglietti: chi legge capisce che cosa manca e che cosa fare."""
from __future__ import annotations

import re
from contextlib import nullcontext
from types import SimpleNamespace

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from qrfacile_app import business_card_ui, gs1_ui, public

ROWS = [{"kind": kind, "img_optimized": f"wine_assets/1/{kind}/optimized.jpg", "updated_at": 1} for kind in ("front", "back")]


@pytest.mark.parametrize("locale,captions,region", [
    ("it", ["Fronte etichetta", "Retro etichetta"], "Immagini etichetta"),
    ("en", ["Front label", "Back label"], "Label images"),
])
def test_photo_captions_follow_the_page_language(locale, captions, region):
    html = public._label_images_html(ROWS, "Falanghina", locale)
    assert re.findall(r"<figcaption>([^<]+)</figcaption>", html) == captions
    assert re.findall(r'alt="([^"]+)"', html) == [f"{caption} Falanghina" for caption in captions]
    assert f'aria-label="{region}"' in html


def print_page(monkeypatch, code, path="/app/wine/7/stampa"):
    cursor = SimpleNamespace(execute=lambda *a: None, fetchone=lambda: code, fetchall=lambda: [])
    connection = SimpleNamespace(cursor=lambda **k: nullcontext(cursor))
    monkeypatch.setattr(gs1_ui, "pg", lambda: nullcontext(connection))
    monkeypatch.setattr(gs1_ui, "_enabled", lambda request: None)
    monkeypatch.setattr(gs1_ui, "_wine", lambda *a: {"winery_id": 4, "wine_name": "Falanghina", "lot": "L01"})
    user = {"id": 9, "email": "a@example.test", "role": "winery"}
    monkeypatch.setattr(gs1_ui, "_require_export_access", lambda *a: user)
    monkeypatch.setattr(gs1_ui, "require_any_role", lambda *a, **k: user)
    monkeypatch.setattr(gs1_ui, "csrf_input", lambda request: "")
    app = FastAPI()
    app.state.app_base_url = "https://example.test"
    app.include_router(gs1_ui.router)
    return TestClient(app).get(path)


@pytest.mark.parametrize("code,said,button", [
    (None, "non ha un codice a barre (EAN)", '<a class="btn btn-primary" href="/app/wine-formats?winery_id=4">Apri Formati ed EAN</a>'),
    ({"gtin": "09506000134352", "lot": "L01", "status": "bozza"}, "Prima pubblica questo lotto",
     '<a class="btn btn-primary" href="/app/wine/7/review">Vai al controllo finale</a>'),
], ids=["senza EAN", "non pubblicato"])
def test_print_page_says_what_is_missing_and_where_to_go(monkeypatch, code, said, button):
    answer = print_page(monkeypatch, code)
    assert answer.status_code == 409 and answer.headers["cache-control"] == "no-store"
    assert said in answer.text and button in answer.text and "GTIN" not in answer.text


@pytest.mark.parametrize("code", [None, {"gtin": "09506000134352", "lot": "L01", "status": "bozza"}])
def test_files_stay_closed_until_the_lot_is_ready(monkeypatch, code):
    answer = print_page(monkeypatch, code, "/app/wine/7/stampa/file")
    assert answer.status_code == 409 and "GTIN" not in answer.text
    with pytest.raises(HTTPException) as refused:
        gs1_ui._print_lot(SimpleNamespace(), 7)
    assert refused.value.status_code == 409


def test_print_forms_have_a_title_and_explain_the_resolution(monkeypatch):
    answer = print_page(monkeypatch, {"gtin": "09506000134352", "lot": "L01", "status": "attiva"})
    assert answer.status_code == 200
    main = answer.text
    titles = [main.index(f"<h2>{title}</h2>") for title in ("Stampa", "Salva queste misure", "Controlla prima di stampare")]
    assert titles == sorted(titles)
    for field in ("roll-dpi", "profile-dpi"):
        assert f'aria-describedby="{field}-aiuto"' in main and main.count(f'id="{field}-aiuto"') == 1
    assert main.count("Serve solo per il file ZPL") == 2


def cards_page(monkeypatch, rows):
    cursor = SimpleNamespace(execute=lambda *a: None, fetchall=lambda: rows)
    connection = SimpleNamespace(cursor=lambda: nullcontext(cursor))
    for name, value in {"owner": lambda request: 9, "db": lambda: nullcontext(connection), "customers": lambda: False,
                        "design_link": lambda key: ""}.items():
        monkeypatch.setattr(business_card_ui, name, value)
    monkeypatch.setattr(business_card_ui.trial, "enabled", lambda: False)
    return business_card_ui.index(SimpleNamespace()).body.decode()


def test_an_empty_card_list_says_so(monkeypatch):
    empty = "Non hai ancora biglietti. Premi «Nuovo biglietto» per creare il primo."
    assert empty in cards_page(monkeypatch, [])
    row = {"slug": "a" * 24, "owner_user_id": 9, "first_name": "Ada", "last_name": "Prova", "live": False, "suspended_at": None}
    assert empty not in cards_page(monkeypatch, [row])
