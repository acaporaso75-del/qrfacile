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


@pytest.mark.parametrize("lang", ["it", "en"])
def test_wine_continuity(monkeypatch, lang):
    from unittest.mock import MagicMock
    from starlette.requests import Request
    from qrfacile_app import public, ai_bindings
    from qrfacile_app.services import wine_ingredients
    from qrfacile_app.shield import files, events, urls

    for module, method in ((files, "health"), (events, "deliver"), (urls, "local")):
        monkeypatch.setattr(
            module, method, lambda *a: pytest.fail("Unexpected service call")
        )
    monkeypatch.setenv("SHIELD_ENABLED", "1")
    monkeypatch.setenv("SHIELD_ENFORCEMENT_MODE", "ENFORCE")
    db = MagicMock()
    cur = db.__enter__.return_value.cursor.return_value.__enter__.return_value
    cur.fetchone.side_effect = [
        {
            "wine_id": 1,
            "wine_name": "Vino sintetico",
            "status": "attiva",
            "slug": "QA",
            "winery_name": "Demo",
            "vintage": "2025",
            "alcohol": "12",
            "volume_ml": 750,
            "lot": "Q1",
        },
        {"energy_kj": 340, "energy_kcal": 81},
        {"contains_sulfites": True},
    ]
    cur.fetchall.side_effect = [
        [{"label": "Uva"}],
        [],
        [{"component": "bottle", "product": "Vetro incolore", "code": "GL 70"}],
        [],
    ]
    monkeypatch.setattr(public, "pg", lambda: db)
    monkeypatch.setattr(public, "_pick_first_col", lambda *a: "name")
    monkeypatch.setattr(ai_bindings, "available", lambda: False)
    monkeypatch.setattr(wine_ingredients, "has_positions", lambda cur: True)
    response = public.public_label(
        Request(
            {
                "type": "http",
                "headers": [],
                "path": "/e/QA",
                "query_string": ("lang=" + lang).encode(),
            }
        ),
        "QA",
    )
    assert response.status_code == 200 and "set-cookie" not in response.headers
    body = response.body.decode().lower()
    assert "vino sintetico" in body and "uva" in body and "81" in body
    assert all(
        term not in body
        for term in ("shield", "analytics", "<script", "utm_", "paypal")
    )


def test_admin_second_factor_qa(monkeypatch, tmp_path):
    import os
    from passlib.totp import TOTP
    from qrfacile_app import admin_otp

    if os.name != "posix":
        pytest.skip("POSIX key permissions")
    monkeypatch.setenv("QRFACILE_ADMIN_OTP_DIR", str(tmp_path))
    monkeypatch.setenv("QRFACILE_ADMIN_OTP_STATE", str(tmp_path / "counters"))
    otp = TOTP.new()
    key = tmp_path / "2.key"
    key.write_text(otp.base32_key, encoding="ascii")
    key.chmod(0o600)
    code = otp.generate().token
    assert not admin_otp.accept(1, code)
    assert not admin_otp.accept(2, "")
    assert admin_otp.accept(2, code)
    assert not admin_otp.accept(2, code)
