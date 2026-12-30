"""Logo della cantina: due file completi o nessuno, il logo precedente resta in uso, messaggi che dicono cosa fare."""
from __future__ import annotations

import errno
import time
from io import BytesIO
from unittest.mock import MagicMock
from urllib.parse import parse_qs, urlsplit

import pytest
from PIL import Image
from starlette.datastructures import Headers, UploadFile

from qrfacile_app import media, winery_logo_ui


def picture(color="red", size=(60, 40), mode="RGB", fmt="PNG") -> bytes:
    out = BytesIO()
    Image.new(mode, size, color).save(out, format=fmt)
    return out.getvalue()


def upload(data: bytes, content_type="image/png"):
    return UploadFile(BytesIO(data), filename="logo.png", headers=Headers({"content-type": content_type}))


@pytest.fixture(autouse=True)
def folder(tmp_path, monkeypatch):
    monkeypatch.setattr(media, "UPLOADS_DIR", str(tmp_path))
    monkeypatch.setattr(time, "time", lambda: 1_700_000_000.0)  # tutto nello stesso istante
    return tmp_path


@pytest.fixture
def send(monkeypatch):
    """Carica dalla pagina; restituisce il messaggio e il logo scritto nel database (None se non cambia)."""
    monkeypatch.setattr(winery_logo_ui, "require_csrf_or_same_origin", lambda *_: None)
    monkeypatch.setattr(winery_logo_ui, "require_any_role", lambda *_: {"id": 1, "role": "winery"})
    monkeypatch.setattr(winery_logo_ui, "_resolve_winery", lambda *_: {"id": 17})

    def call(data, content_type="image/png"):
        pg = MagicMock()
        monkeypatch.setattr(winery_logo_ui, "pg", pg)
        response = winery_logo_ui.winery_logo_upload(object(), upload(data, content_type))
        assert response.status_code == 303
        query = parse_qs(urlsplit(response.headers["location"]).query)
        execute = pg.return_value.__enter__.return_value.cursor.return_value.__enter__.return_value.execute
        updates = [c.args[1] for c in execute.call_args_list if "UPDATE wineries" in c.args[0]]
        assert len(updates) <= 1 and all(winery == 17 for _, winery in updates)
        return query.get("err", query.get("msg"))[0], updates[0][0] if updates else None

    return call


def contents(folder):
    return {path.name: path.read_bytes() for path in folder.iterdir()}


def test_uploads_in_the_same_instant_keep_both_pairs(folder):
    pairs = [media.process_logo(upload(picture(color)), 17) for color in ("red", "blue")]
    assert set(pairs[0].values()).isdisjoint(pairs[1].values())
    assert set(contents(folder)) == {name for pair in pairs for name in pair.values()}
    for pair, color in zip(pairs, ((255, 0, 0), (0, 0, 255)), strict=True):
        assert pair["thumb_path"] == pair["logo_path"].removesuffix(".png") + "_thumb.webp"
        for key, fmt in (("logo_path", "PNG"), ("thumb_path", "WEBP")):
            with Image.open(folder / pair[key]) as saved:
                assert saved.format == fmt
                assert all(abs(a - b) < 12 for a, b in zip(saved.convert("RGB").getpixel((5, 5)), color, strict=True))


def test_replacing_the_logo_keeps_the_previous_files(folder, send):
    message, first = send(picture("red"))
    assert message == "Logo cantina aggiornato"
    before = contents(folder)
    message, second = send(picture((0, 0, 255, 90), mode="RGBA"))
    assert message == "Logo cantina aggiornato"
    assert first != second
    after = contents(folder)
    assert len(before) == 2 and len(after) == 4
    assert {name: after[name] for name in before} == before
    with Image.open(folder / second) as saved:
        assert saved.mode == "RGBA" and saved.getpixel((5, 5))[3] == 90


@pytest.mark.parametrize("fmt", ["PNG", "WEBP"], ids=["primo file", "secondo file"])
@pytest.mark.parametrize("code", [errno.ENOSPC, errno.EIO], ids=["disco pieno", "altro errore"])
def test_failed_write_leaves_no_new_file_and_keeps_the_logo(folder, send, monkeypatch, fmt, code):
    send(picture("red"))
    before = contents(folder)
    original = Image.Image.save

    def failing(self, target, format=None, **options):
        if format != fmt:
            return original(self, target, format=format, **options)
        if hasattr(target, "write"):
            target.write(b"incompleto")
        else:
            with open(target, "wb") as out:
                out.write(b"incompleto")
        raise OSError(code, "errore simulato")

    data = picture("blue")
    monkeypatch.setattr(Image.Image, "save", failing)
    message, saved = send(data)
    assert saved is None
    assert contents(folder) == before
    assert "Assistenza" in message and "Logo non valido" not in message
    assert ("Spazio insufficiente" in message) is (code == errno.ENOSPC)


@pytest.mark.parametrize("data, content_type, expected", [
    (picture(size=(400, 400)) + b"0" * media.MAX_UPLOAD_BYTES, "image/png", ("troppo grande", "5 MB")),
    (picture(size=(7000, 6000), mode="1", color=0), "image/png", ("troppo grande", "40 milioni di pixel")),
    (picture(fmt="GIF"), "image/gif", ("Logo non valido", "PNG, JPG o WebP")),
    (picture(fmt="GIF"), "image/png", ("Logo non valido", "PNG, JPG o WebP")),
    (b"solo testo " * 30, "image/png", ("Logo non valido", "PNG, JPG o WebP")),
    (picture("red", (300, 300))[:-60], "image/png", ("Logo non valido", "PNG, JPG o WebP")),
    (b"", "image/png", ("Logo non valido", "vuoto")),
], ids=["peso", "pixel", "gif", "gif rinominata", "testo", "incompleta", "vuoto"])
@pytest.mark.filterwarnings("ignore::PIL.Image.DecompressionBombWarning")  # come in esercizio
def test_refused_file_says_what_to_do(folder, send, data, content_type, expected):
    message, saved = send(data, content_type)
    assert saved is None and contents(folder) == {}
    for words in expected:
        assert words in message
    assert "Assistenza" not in message

@pytest.mark.parametrize("call", [1, 2], ids=["primo file", "secondo file"])
def test_failed_flush_to_disk_leaves_no_new_file_and_is_logged(folder, send, monkeypatch, caplog, call):
    send(picture("red"))
    before, calls, original = contents(folder), [], media.os.fsync

    def failing(descriptor):
        calls.append(descriptor)
        if len(calls) == call:
            raise OSError(errno.ENOSPC, "errore simulato")
        return original(descriptor)

    monkeypatch.setattr(media.os, "fsync", failing)
    message, saved = send(picture("blue"))
    assert len(calls) == call and saved is None
    assert contents(folder) == before
    assert "Spazio insufficiente" in message
    assert [record for record in caplog.records if record.name.startswith("qrfacile")]
