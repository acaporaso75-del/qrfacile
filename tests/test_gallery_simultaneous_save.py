"""Galleria Link: scritture sovrapposte su disco temporaneo, senza richieste di rete."""
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, Event, local
from types import SimpleNamespace
import os

import pytest

from qrfacile_app.modules.content_types import gallery
from tests.test_g14_immagini import contents, picture
from tests.test_g15_ritocchi import gallery_save


@pytest.mark.parametrize("existing", [True, False], ids=["sostituzione", "prima-foto"])
@pytest.mark.parametrize("interrupted", [True, False], ids=["un-errore-fsync", "due-successi"])
def test_same_picture_two_writers(tmp_path, monkeypatch, existing, interrupted):
    monkeypatch.setattr(gallery, "get_uploads_dir", lambda: tmp_path)
    data = picture("red")
    expected = gallery_save(data) if existing else None
    before = contents(tmp_path)
    ready = Barrier(3, timeout=15)
    release = Event()
    writer = local()

    def sync(fd):
        # Both handles have flushed. Neither writer may have published yet.
        ready.wait()
        assert release.wait(15)
        if interrupted and writer.index == 0:
            raise OSError("fsync simulato")
        os.fsync(fd)

    monkeypatch.setattr(gallery, "os", SimpleNamespace(fsync=sync, replace=os.replace))

    def store(index):
        writer.index = index
        return gallery_save(data)

    with ThreadPoolExecutor(max_workers=2) as pool:
        first, second = [pool.submit(store, i) for i in range(2)]
        try:
            ready.wait()
            assert len(list(tmp_path.rglob("*.tmp"))) == 2
            public = {p.relative_to(tmp_path).as_posix(): p.read_bytes()
                      for p in tmp_path.rglob("*.png")}
            assert public == {k: v for k, v in before.items() if k.endswith(".png")}
        finally:
            release.set()
        result = second.result()
        if interrupted:
            with pytest.raises(OSError, match="fsync simulato"):
                first.result()
        else:
            assert first.result() == result

    assert not list(tmp_path.rglob("*.tmp"))
    if existing:
        assert result == expected and contents(tmp_path) == before
    files = [p for p in tmp_path.rglob("*") if p.is_file()]
    assert [p.relative_to(tmp_path).as_posix() for p in files] == result["images"]
    with gallery.Image.open(files[0]) as image:
        assert image.size == (120, 90)
        assert image.getpixel((0, 0)) == (255, 0, 0)
