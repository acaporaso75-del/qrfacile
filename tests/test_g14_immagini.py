"""Foto del vino e logo della mini-pagina: se il salvataggio non riesce restano solo i file di prima, interi."""
from __future__ import annotations

import errno
import os
from io import BytesIO
from types import SimpleNamespace

import pytest
from PIL import Image

from qrfacile_app import wine_images_ui
from qrfacile_app.modules.content_types import minipage


def picture(color, fmt="PNG") -> bytes:
    out = BytesIO()
    Image.new("RGB", (120, 90), color).save(out, format=fmt)
    return out.getvalue()


def contents(folder):
    return {path.relative_to(folder).as_posix(): path.read_bytes() if path.is_file() else None
            for path in folder.rglob("*")}


@pytest.fixture(autouse=True)
def folder(tmp_path, monkeypatch):
    for module in (minipage, wine_images_ui):
        monkeypatch.setattr(module, "get_uploads_dir", lambda: tmp_path)
    return tmp_path


def fail_save(patch, number):
    """La scrittura numero ``number`` si interrompe a metà, come con il disco pieno."""
    original, calls = Image.Image.save, []

    def save(self, target, *args, **options):
        calls.append(1)
        if len(calls) != number:
            return original(self, target, *args, **options)
        if hasattr(target, "write"):
            target.write(b"incompleto")
        else:
            with open(target, "wb") as out:
                out.write(b"incompleto")
        raise OSError(errno.ENOSPC, "errore simulato")

    patch.setattr(Image.Image, "save", save)


def fail_replace(patch, target):
    """Non riesce, una volta sola, a mettere i file nuovi al loro posto."""
    original, failed = os.replace, []

    def replace(source, destination, **options):
        if os.fspath(destination) == os.fspath(target) and not failed:
            failed.append(1)
            raise OSError(errno.EIO, "errore simulato")
        return original(source, destination, **options)

    patch.setattr(os, "replace", replace)
    return failed


def minipage_save(data, previous=None):
    upload = SimpleNamespace(filename="logo.png", file=BytesIO(data))
    return minipage.MiniPageType().parse({"minipage_title": "Prova"}, {"minipage_logo": upload}, previous, qr_item_id=7)


@pytest.mark.parametrize("color", ["red", "blue"], ids=["stesso logo", "logo diverso"])
def test_failed_minipage_logo_keeps_the_previous_one(folder, monkeypatch, color):
    previous = minipage_save(picture("red"))
    before, data = contents(folder), picture(color)
    with monkeypatch.context() as patch:
        fail_save(patch, 1)
        with pytest.raises(OSError):
            minipage_save(data, previous)
    assert contents(folder) == before
    # Finito il guasto lo stesso caricamento riesce e il file di prima è ancora lì.
    logo = minipage_save(data, previous)["logo"]
    after = contents(folder)
    assert set(after) == set(before) | {logo} and after[previous["logo"]] == before[previous["logo"]]
    with Image.open(folder / logo) as saved:
        saved.load()
        assert saved.format == "PNG"


def test_failed_first_minipage_logo_leaves_no_file(folder, monkeypatch):
    data = picture("red")
    fail_save(monkeypatch, 1)
    with pytest.raises(OSError):
        minipage_save(data)
    assert [path for path in folder.rglob("*") if path.is_file()] == []


def test_minipage_logo_not_put_in_place_leaves_the_previous_one(folder, monkeypatch):
    previous = minipage_save(picture("red"))
    before = contents(folder)
    failed = fail_replace(monkeypatch, folder / previous["logo"])
    with pytest.raises(OSError):
        minipage_save(picture("red"), previous)
    assert failed and contents(folder) == before


@pytest.fixture
def photo(folder, monkeypatch):
    """Carica una foto del fronte; con un errore il database non viene aperto."""
    def closed():
        raise AssertionError("il database non va cambiato")

    monkeypatch.setattr(wine_images_ui, "pg", closed)
    wine_images_ui._save_images(41, "front", picture("red"), ".png")
    wine_images_ui._save_images(41, "back", picture("green"), ".png")
    # Il lavoro di un'altra richiesta: non va toccato.
    other = folder / "wine_assets" / "41" / ".front-altra"
    other.mkdir()
    (other / "original.png").write_bytes(b"altra richiesta")
    return lambda data: wine_images_ui._store_photo(41, "front", "foto.png", data)


@pytest.mark.parametrize("number", [1, 2, 3], ids=["originale", "ottimizzata", "miniatura"])
def test_failed_photo_leaves_no_temporary_folder(folder, photo, monkeypatch, number):
    before, data = contents(folder), picture("blue")
    fail_save(monkeypatch, number)
    assert "err=" in photo(data).headers["location"]
    assert contents(folder) == before


def test_photo_not_put_in_place_keeps_the_previous_one(folder, photo, monkeypatch):
    before = contents(folder)
    failed = fail_replace(monkeypatch, folder / "wine_assets" / "41" / "front")
    assert "err=" in photo(picture("blue")).headers["location"]
    assert failed and contents(folder) == before


def test_replaced_photo_leaves_only_the_new_files(folder, photo):
    before = contents(folder)
    paths = wine_images_ui._save_images(41, "front", picture("blue", "JPEG"), ".jpg")
    after = contents(folder)
    front = "wine_assets/41/front"
    assert {name for name in after if name.startswith(front + "/")} == set(paths.values())
    assert {n: v for n, v in after.items() if not n.startswith(front)} == {n: v for n, v in before.items() if not n.startswith(front)}
    with Image.open(folder / paths["img_optimized"]) as saved:
        assert saved.convert("RGB").getpixel((5, 5))[2] > 200
