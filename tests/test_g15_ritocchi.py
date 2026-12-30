"""Foto della galleria, foto del vino messe da parte e «Accedi» con il database che non risponde."""
from __future__ import annotations

import os
from contextlib import contextmanager
from io import BytesIO
from types import SimpleNamespace

import pytest

from qrfacile_app import auth_routes, wine_images_ui
from qrfacile_app.modules import switches
from qrfacile_app.modules.content_types import gallery
from tests.test_g14_immagini import contents, fail_replace, fail_save, picture


@pytest.fixture
def folder(tmp_path, monkeypatch):
    for module in (gallery, wine_images_ui):
        monkeypatch.setattr(module, "get_uploads_dir", lambda: tmp_path)
    return tmp_path


def gallery_save(data, previous=None):
    upload = SimpleNamespace(filename="foto.png", file=BytesIO(data))
    return gallery.GalleryType().parse({"gallery_title": "Prova"}, {"gallery_image_1": upload}, previous, qr_item_id=7)


@pytest.mark.parametrize("color", ["red", "blue"], ids=["stessa foto", "foto diversa"])
def test_failed_gallery_photo_keeps_the_previous_one(folder, monkeypatch, color):
    previous = gallery_save(picture("red"))
    before, data = contents(folder), picture(color)
    with monkeypatch.context() as patch:
        fail_save(patch, 1)
        with pytest.raises(OSError):
            gallery_save(data, previous)
    assert contents(folder) == before
    # Finito il guasto lo stesso caricamento riesce e la foto di prima è ancora lì.
    images = gallery_save(data, previous)["images"]
    after = contents(folder)
    assert set(after) == set(before) | set(images)
    assert after[previous["images"][0]] == before[previous["images"][0]]


def test_failed_first_gallery_photo_leaves_no_file(folder, monkeypatch):
    data = picture("red")
    fail_save(monkeypatch, 1)
    with pytest.raises(OSError):
        gallery_save(data)
    assert [path for path in folder.rglob("*") if path.is_file()] == []


def test_gallery_photo_not_put_in_place_leaves_the_previous_one(folder, monkeypatch):
    previous = gallery_save(picture("red"))
    before = contents(folder)
    failed = fail_replace(monkeypatch, folder / previous["images"][0])
    with pytest.raises(OSError):
        gallery_save(picture("red"), previous)
    assert failed and contents(folder) == before


@pytest.mark.parametrize("newer", [True, False], ids=["posto occupato", "posto libero"])
def test_a_photo_that_cannot_go_back_is_never_deleted(folder, monkeypatch, newer):
    """Chi trova il posto occupato non sa se quella foto è più nuova: quella messa da parte non si cancella."""
    wine_images_ui._save_images(41, "front", picture("red"), ".png")
    front = folder / "wine_assets" / "41" / "front"
    before, other = contents(front), picture("green")
    original = os.replace

    def replace(source, destination, **options):
        if os.fspath(destination) != os.fspath(front):
            return original(source, destination, **options)
        if newer and not front.exists():
            front.mkdir()
            (front / "original.png").write_bytes(other)
        raise OSError("errore simulato")

    monkeypatch.setattr(os, "replace", replace)
    with pytest.raises(OSError, match="errore simulato"):
        wine_images_ui._save_images(41, "front", picture("blue"), ".png")
    aside = [path for path in front.parent.iterdir() if path != front]
    assert len(aside) == 1 and aside[0].name.endswith("-prima") and contents(aside[0]) == before
    if newer:
        assert contents(front) == {"original.png": other}


@pytest.fixture
def clean_switches():
    switches.clear_cache()
    yield
    switches.clear_cache()


@pytest.mark.parametrize("module", ["menu", "events", "quiz", "warehouse"])
def test_login_asks_a_silent_database_only_once(clean_switches, monkeypatch, module):
    asked = []

    def silent():
        asked.append(1)
        raise TimeoutError("nessuna risposta")

    monkeypatch.setattr(switches, "pg", silent)
    # La pagina legge prima l'interruttore di QR Link, poi quello del modulo chiesto.
    assert switches.is_enabled("link") is False
    assert auth_routes._module_on(module) is False
    assert len(asked) == 1


def test_a_readable_switch_is_still_read(clean_switches, monkeypatch):
    class Cursor:
        def __enter__(self):
            return self

        def __exit__(self, *_):
            return False

        def execute(self, _sql, values):
            self.key = values[0]

        def fetchone(self):
            return (self.key == "menu",)

    @contextmanager
    def working():
        yield SimpleNamespace(cursor=Cursor)

    def broken():
        raise TimeoutError("nessuna risposta")

    monkeypatch.setattr(switches, "pg", broken)
    assert switches.is_enabled("link") is False
    # Una lettura riuscita dopo il guasto fa ripartire subito anche le altre.
    monkeypatch.setattr(switches, "pg", working)
    assert switches.is_enabled("quiz") is False
    assert auth_routes._module_on("menu") is True
