from io import BytesIO

import pytest
from fastapi import UploadFile
from PIL import Image

from qrfacile_app import media_labels


@pytest.mark.parametrize("mode", ["RGBA", "LA", "P", "RGB"])
def test_transparent_label_is_composited_on_white_in_all_previews(mode, tmp_path, monkeypatch):
    monkeypatch.setenv("UPLOADS_DIR", str(tmp_path))
    if mode == "P":
        image = Image.new("P", (120, 40))
        image.putpalette([0, 0, 0, 40, 40, 40])
        image.info["transparency"] = 0
        image.paste(1, (60, 0, 120, 40))
    elif mode == "RGB":
        image = Image.new("RGB", (120, 40), (0, 0, 0))
        image.info["transparency"] = (0, 0, 0)
        image.paste((40, 40, 40), (60, 0, 120, 40))
    else:
        image = Image.new(mode, (120, 40), (0,) * len(mode))
        # Half-transparent black appears grey on the white label background.
        image.paste((0,) * (len(mode) - 1) + (128,), (60, 0, 120, 40))
    data = BytesIO()
    image.save(data, format="PNG")
    data.seek(0)
    previews = media_labels.process_label_image(UploadFile(file=data), 3, 9)
    assert len(previews) == 3
    expected_right = 127 if mode in ("RGBA", "LA") else 40
    for path in previews.values():
        with Image.open(tmp_path / path) as saved:
            rgb = saved.convert("RGB")
            assert min(rgb.getpixel((20, 20))) >= 251
            assert all(abs(channel - expected_right) <= 4 for channel in rgb.getpixel((100, 20)))
