"""Galleria e mini-pagina: solo i formati ammessi arrivano al lettore delle immagini."""
from io import BytesIO
from types import SimpleNamespace

import pytest
from PIL import Image

from qrfacile_app.modules.content_types import gallery, minipage
from qrfacile_app.modules.content_types.base import ContentError

ENTRIES = pytest.mark.parametrize("module, save", [(gallery, gallery._save_image), (minipage, minipage._save_logo)],
                                  ids=["galleria", "mini-pagina"])


def _upload(fmt):
    data = BytesIO()
    Image.new("RGB", (120, 90)).save(data, format=fmt)
    data.seek(0)
    return SimpleNamespace(filename="foto.png", file=data)


@ENTRIES
@pytest.mark.parametrize("fmt", ["JPEG", "PNG", "WEBP"])
def test_allowed_formats_are_saved(module, save, fmt, tmp_path, monkeypatch):
    monkeypatch.setattr(module, "get_uploads_dir", lambda: str(tmp_path))
    with Image.open(tmp_path / save(_upload(fmt), 1)) as saved:
        assert (saved.format, saved.size) == ("PNG", (120, 90))


@ENTRIES
@pytest.mark.parametrize("fmt", ["TIFF", "EPS", "GIF", "BMP"])
def test_other_formats_never_reach_their_decoder(module, save, fmt, tmp_path, monkeypatch):
    monkeypatch.setattr(module, "get_uploads_dir", lambda: str(tmp_path))
    upload = _upload(fmt)
    Image.init()
    used = []
    factory, accept = Image.OPEN[fmt]
    monkeypatch.setitem(Image.OPEN, fmt, (lambda *args: used.append(fmt) or factory(*args), accept))
    with pytest.raises(ContentError, match="JPG, PNG o WebP"):
        save(upload, 1)
    assert used == [] and list(tmp_path.iterdir()) == []
