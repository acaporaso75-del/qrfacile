"""Limiti sulle immagini caricate ed elaborazione fuori dal ciclo delle richieste."""
from __future__ import annotations

import asyncio
import re
import threading
import time
from contextlib import asynccontextmanager
from io import BytesIO
from types import SimpleNamespace

import pytest
from PIL import Image, ImageFile
from starlette.datastructures import UploadFile

from qrfacile_app import business_card_ui, media, media_labels, wine_images_ui
from qrfacile_app.modules import billing_ui
from qrfacile_app.modules.link import app_ui


def _image(fmt="PNG", size=(120, 90), mode="RGB") -> bytes:
    out = BytesIO()
    Image.new(mode, size).save(out, format=fmt)
    return out.getvalue()


def _upload(data: bytes, content_type="image/png"):
    return SimpleNamespace(filename="foto.png", content_type=content_type, size=len(data), file=BytesIO(data))


def _logo(data):
    try:
        media.process_logo(_upload(data), 1)
    except ValueError:
        return False
    return True


def _wine(data):
    return wine_images_ui._validate_image_bytes(data) is not None


def _label(data):
    try:
        media_labels.process_label_image(_upload(data), 1, 1)
    except media_labels.LabelImageInputError:
        return False
    return True


ENTRIES = pytest.mark.parametrize("accepts", [_logo, _wine, _label])


@pytest.fixture(autouse=True)
def uploads(tmp_path, monkeypatch):
    monkeypatch.setenv("UPLOADS_DIR", str(tmp_path))
    monkeypatch.setattr(media, "UPLOADS_DIR", str(tmp_path))
    return tmp_path


@ENTRIES
@pytest.mark.parametrize("fmt", ["JPEG", "PNG", "WEBP"])
def test_supported_formats_are_accepted(accepts, fmt):
    assert accepts(_image(fmt)) is True


@ENTRIES
@pytest.mark.filterwarnings("ignore::PIL.Image.DecompressionBombWarning")  # come in esercizio
def test_pixel_limit_is_checked_before_decoding(accepts, monkeypatch):
    data = _image(size=(7000, 6000), mode="1")  # 42 MP, pochi KB
    decoded = []
    load = ImageFile.ImageFile.load
    monkeypatch.setattr(ImageFile.ImageFile, "load", lambda self: decoded.append(self.size) or load(self))
    assert accepts(data) is False
    assert decoded == []


@pytest.mark.parametrize("module, accepts", [(media, _logo), (wine_images_ui, _wine)])
def test_image_exactly_at_the_limit_is_accepted(module, accepts, monkeypatch):
    monkeypatch.setattr(module, "MAX_IMAGE_PIXELS", 120 * 90)
    assert accepts(_image()) is True
    assert accepts(_image(size=(121, 90))) is False


@ENTRIES
@pytest.mark.parametrize("fmt", ["TIFF", "EPS", "GIF", "BMP"])
def test_other_formats_never_reach_their_decoder(accepts, fmt, monkeypatch):
    data = _image(fmt)
    Image.init()
    used = []
    factory, accept = Image.OPEN[fmt]
    monkeypatch.setitem(Image.OPEN, fmt, (lambda *args: used.append(fmt) or factory(*args), accept))
    assert accepts(data) is False
    assert used == []


class _Slow:
    """Lavoro lento: finisce bene solo se nel frattempo un'altra richiesta viene servita."""

    def __init__(self, result):
        self.result = result
        self.started = threading.Event()
        self.release = threading.Event()
        self.others_served = None

    def __call__(self, *_args, **_kwargs):
        self.started.set()
        self.others_served = self.release.wait(3)
        if isinstance(self.result, Exception):
            raise self.result
        return self.result

    def run(self, call):
        async def light_request():
            while not self.started.is_set():
                await asyncio.sleep(0.01)
            self.release.set()

        async def both():
            return (await asyncio.wait_for(asyncio.gather(call(), light_request()), 10))[0]

        response = asyncio.run(both())
        assert self.others_served is True, "la richiesta leggera ha dovuto aspettare"
        return response


@pytest.fixture
def wine_area(monkeypatch):
    monkeypatch.setattr(wine_images_ui, "require_csrf_or_same_origin", lambda *_: None)
    monkeypatch.setattr(wine_images_ui, "require_any_role", lambda *_a, **_k: {"id": 1, "role": "winery"})
    monkeypatch.setattr(wine_images_ui, "require_studio_wine_assignment", lambda *_: None)
    monkeypatch.setattr(wine_images_ui, "_wine", lambda *_: {"winery_id": 9})

    class Database:
        def __enter__(self):
            return self

        def __exit__(self, *_):
            return False

        def cursor(self, **_):
            return self

    monkeypatch.setattr(wine_images_ui, "pg", Database)

    def upload(wine_id=41):
        file = UploadFile(BytesIO(_image()), filename="foto.png")
        return wine_images_ui.images_upload(SimpleNamespace(), wine_id, "front", file)

    return upload


def test_wine_image_does_not_block_other_requests(wine_area, monkeypatch):
    slow = _Slow(None)
    monkeypatch.setattr(wine_images_ui, "_validate_image_bytes", slow)
    assert "err=" in slow.run(wine_area).headers["location"]


def test_heavy_images_are_processed_one_at_a_time(wine_area, monkeypatch):
    active, peak = [], []

    def busy(_data):
        active.append(1)
        peak.append(len(active))
        time.sleep(0.05)
        active.pop()

    monkeypatch.setattr(wine_images_ui, "_validate_image_bytes", busy)

    async def together():
        await asyncio.gather(*(wine_area(number) for number in range(4)))

    asyncio.run(together())
    assert peak == [1, 1, 1, 1]


@pytest.mark.parametrize("kind", ["gallery", "link"])
def test_link_content_does_not_block_other_requests(kind, monkeypatch):
    slow = _Slow("salvato")
    monkeypatch.setattr(app_ui, "require_csrf_or_same_origin", lambda *_: None)
    monkeypatch.setattr(app_ui, "_user", lambda *_: {"id": 1, "role": "business"})
    monkeypatch.setattr(app_ui, "_save_link_content", slow)

    @asynccontextmanager
    async def form():
        yield {"type": kind}
        assert slow.others_served is not None  # i file restano aperti fino alla fine

    assert slow.run(lambda: app_ui.link_content_post(SimpleNamespace(form=form), 42)) == "salvato"


def test_business_card_image_does_not_block_other_requests(monkeypatch):
    slow = _Slow(ValueError("Immagine non valida"))
    monkeypatch.setattr(business_card_ui, "owner", lambda *_: 1)
    monkeypatch.setattr(business_card_ui, "require_csrf", lambda *_: None)
    monkeypatch.setattr(business_card_ui, "image_data", slow)
    monkeypatch.setattr(business_card_ui, "editor", lambda *args, **_: args[5])

    async def form(**_):
        return {"intent": "draft", "first_name": "Anna", "last_name": "Prova",
                "logo": UploadFile(BytesIO(_image()), filename="logo.png")}

    request = SimpleNamespace(headers={"content-length": "2000"}, form=form)
    assert slow.run(lambda: business_card_ui.save(request, "new")) == "Immagine non valida"


def test_vat_check_does_not_block_other_requests(monkeypatch):
    slow, saved = _Slow(True), []

    class Database:
        def __enter__(self):
            return self

        def __exit__(self, *_):
            return False

        def cursor(self):
            return self

        def commit(self):
            pass

    monkeypatch.setattr(billing_ui, "require_csrf_or_same_origin", lambda *_: None)
    monkeypatch.setattr(billing_ui, "require_any_role", lambda *_: {"id": 1})
    monkeypatch.setattr(billing_ui, "normalize_billing_profile", lambda _: {"country": "DE", "vat_number": "DE1"})
    monkeypatch.setattr(billing_ui, "vies_check", slow)
    monkeypatch.setattr(billing_ui, "pg", Database)
    monkeypatch.setattr(billing_ui, "save_billing_profile", lambda _cur, _uid, profile: saved.append(profile))

    async def form():
        return {}

    response = slow.run(lambda: billing_ui.billing_profile_post(SimpleNamespace(form=form)))
    assert response.status_code == 303 and saved[0]["vies_valid"] is True


@pytest.mark.parametrize("status, main", [("attiva", True), ("bozza", False)])
def test_print_pdf_is_the_main_download_once_published(monkeypatch, status, main):
    row = {"id": 42, "slug": "PROVA", "title": "Prova", "status": status, "stats_level": "none",
           "payload": {"type": "link", "content": {"link": {"url": "https://example.com"}}}}

    class Database:
        def __enter__(self):
            return self

        def __exit__(self, *_):
            return False

        def cursor(self, **_):
            return self

    monkeypatch.setattr(app_ui, "_user", lambda *_: {"id": 1, "role": "business"})
    monkeypatch.setattr(app_ui, "pg", Database)
    monkeypatch.setattr(app_ui, "_owned", lambda *_a, **_k: row)
    monkeypatch.setattr(app_ui, "csrf_input", lambda *_: "")
    monkeypatch.setattr(app_ui, "_public_url", lambda *_: "https://example.com/d/PROVA")
    html = app_ui.link_detail(SimpleNamespace(), 42).body.decode()
    downloads = re.findall(r'<a class="([^"]+)" href="/app/link/42/qr\.(\w+)" download>([^<]+)</a>', html)
    assert [(fmt, text) for _, fmt, text in downloads] == [
        ("pdf", "Scarica PDF per la stampa"), ("png", "Scarica PNG"), ("svg", "Scarica SVG")]
    assert ["btn-primary" in css for css, _, _ in downloads] == [main, False, False]
