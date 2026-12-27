import pytest
from fastapi import HTTPException

from qrfacile_app.ai_design import (
    SAMPLES,
    STYLES,
    design_link,
    enabled,
    palette,
    sample,
)
from qrfacile_app.ai_studio import cards, guard


@pytest.mark.parametrize(
    "env,mode,flag",
    [
        ("production", "live", "1"),
        ("production", "sandbox", "1"),
        ("staging", "live", "1"),
        ("staging", "sandbox", "0"),
    ],
)
def test_ai_staging_only(monkeypatch, env, mode, flag):
    for name, value in (
        ("APP_ENV", env),
        ("PAYPAL_MODE", mode),
        ("QRFACILE_AI_STUDIO", flag),
    ):
        monkeypatch.setenv(name, value)
    assert not enabled()
    assert not design_link("wine")
    with pytest.raises(HTTPException) as err:
        guard("wine")
    assert err.value.status_code == 404


@pytest.mark.parametrize("key", list(SAMPLES))
def test_three_safe_nontransactional_proposals(key, monkeypatch):
    monkeypatch.setenv("APP_ENV", "staging")
    monkeypatch.setenv("PAYPAL_MODE", "sandbox")
    monkeypatch.setenv("QRFACILE_AI_STUDIO", "1")
    assert "/app/ai/" + key in design_link(key)
    data = sample(key)
    data.update(company="<script>alert(1)</script>", title="A & B")
    result = cards(key, data, list(STYLES)[:3], 1)
    assert result.count('class="concept"') == 3
    assert "<script>" not in result and "A &amp; B" in result
    assert all(
        s not in result.lower()
        for s in ("paypal", "checkout", "/billing", "/publish", "<form")
    )
    assert all(f"?choose={i}" in result for i in range(3))


def test_custom_brand_contrast():
    for color in ("#ffffff", "#000000", "#ffff00", "#f0f0f0"):
        ink, light = palette("Terra", color)
        assert max(bytes.fromhex(ink[1:])) <= 82
        assert min(bytes.fromhex(light[1:])) >= 195


def test_phone_image_with_orientation_at_limit():
    import base64
    from io import BytesIO

    from PIL import Image

    from qrfacile_app.ai_studio import MAX_IMAGE, studio_image

    raw = BytesIO()
    exif = Image.Exif()
    exif[274] = 6
    exif[315] = "Synthetic"
    Image.new("RGB", (4032, 3024), "navy").save(raw, "JPEG", exif=exif)
    raw.write(bytes(MAX_IMAGE - raw.tell()))
    result = studio_image(raw)
    with Image.open(BytesIO(base64.b64decode(result))) as out:
        assert out.size == (960, 1280)
        assert not out.getexif()
    with pytest.raises(ValueError, match="10 MB"):
        studio_image(BytesIO(raw.getvalue() + b"x"))


def test_transparent_logo_and_corrupt_file():
    import base64
    from io import BytesIO

    from PIL import Image

    from qrfacile_app.ai_studio import studio_image

    raw = BytesIO()
    Image.new("RGBA", (120, 140), (0, 128, 64, 100)).save(raw, "PNG")
    with Image.open(BytesIO(base64.b64decode(studio_image(raw)))) as out:
        assert out.getpixel((1, 1))[3] == 100
    with pytest.raises(ValueError):
        studio_image(BytesIO(b"not an image"))
