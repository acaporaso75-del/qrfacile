from io import BytesIO

import pytest
from PIL import Image

from qrfacile_app.shield.files import validate
from qrfacile_app.shield.urls import evaluate
from qrfacile_app.upload_guard import Refused


def image(fmt="PNG"):
    f = BytesIO()
    Image.new("RGB", (24, 24), "blue").save(f, fmt)
    return f


@pytest.mark.parametrize(
    "ext,fmt", [(".jpg", "JPEG"), (".png", "PNG"), (".webp", "WEBP")]
)
def test_formats(ext, fmt):
    validate(image(fmt), ext, "image")


@pytest.mark.parametrize(
    "ext,data", [(".svg", b"<svg/>"), (".jpg", image().getvalue()), (".png", b"bad")]
)
def test_reject(ext, data):
    with pytest.raises(Refused):
        validate(BytesIO(data), ext, "image")


def test_size():
    with pytest.raises(Refused) as exc:
        validate(BytesIO(bytes(21 << 20)), ".png", "image")
    assert exc.value.status == 413


@pytest.mark.parametrize(
    "target",
    [
        "https://[::1]/",
        "http://127.0.0.1/",
        "http://192.168.10.1",
        "https://[fd00::1]",
        "http://169.254.169.254",
        "http://localhost",
        "ftp://demo.example",
        "https://demo.internal",
        "https://user@demo.example",
    ],
)
def test_private(target):
    assert (
        evaluate(target, lambda _: pytest.fail("Unexpected provider call"))[0]
        == "BLOCKED"
    )


def test_reputation():
    a, b = "https://a.example/", "https://b.example/"
    provider = {a: "VERIFIED", b: "BLOCKED"}.__getitem__
    assert evaluate(a, provider)[0] == "VERIFIED"
    assert evaluate(b, provider)[1] == "CONFIRMED"
    assert evaluate(a, provider, redirects=[b])[0] == "BLOCKED"
    assert evaluate(a, provider, redirects=[a])[0] == "HIGH_RISK"
    assert evaluate(a, provider, redirects=["http://[::1]/"])[0] == "BLOCKED"
    assert evaluate(a, lambda _: "DOWN")[0] == "UNKNOWN"
    assert evaluate(a, lambda _: "UNKNOWN")[0] == "REVIEW_REQUIRED"
    assert evaluate(a, provider, changes=8)[0] == "SUSPICIOUS"
    assert evaluate(a, provider, reports=1)[0] == "SUSPICIOUS"


def test_lookup_fixture():
    from qrfacile_app.shield.providers import WebRiskFixture

    url = "https://a.example/"
    provider = WebRiskFixture(
        {url: {"threat": {"threatTypes": ["SOCIAL_ENGINEERING"]}}}
    )
    assert evaluate(url, provider) == ("BLOCKED", "CONFIRMED")
    assert provider(url + "?private=1") == "DOWN"
    assert provider("https://another.invalid/") == "DOWN"
