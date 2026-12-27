from io import BytesIO
from types import SimpleNamespace
from zipfile import ZipFile

import pytest
from fastapi import HTTPException
from PIL import Image
from qrfacile_app import (
    business_card_social as art,
    business_card_ui as cards,
    smartcard_ui as ui,
)
from qrfacile_app.business_card import clean_profile

SLUG = "a" * 24
URL = "https://qrfacile.it/c/" + SLUG
DATA = clean_profile(
    dict(
        first_name="Ada",
        last_name="D'Èlia",
        job_title="Designer",
        company="Prova <Studio>",
        accent="#00fffa",
        direct_email="unused@example.org",
    )
)
REQUEST = SimpleNamespace(
    app=SimpleNamespace(state=SimpleNamespace(app_base_url="https://qrfacile.it"))
)


@pytest.fixture
def live(monkeypatch):
    row = dict(
        slug=SLUG,
        owner_user_id=7,
        published=DATA,
        draft=dict(DATA, first_name="NONPUBBLICO"),
        suspended_at=None,
    )
    monkeypatch.setattr(cards, "card_row", lambda *a: row)
    monkeypatch.setattr(cards, "owner", lambda _: 7)
    monkeypatch.setenv("QRFACILE_VCARD_PILOT", "1")
    monkeypatch.setenv("QRFACILE_VCARD_BASE_URL", "https://qrfacile.it")
    return row


@pytest.mark.parametrize("kind", art.FORMATS)
def test_png_metadata_and_size(kind):
    raw = art.asset(DATA, URL, "classico", kind)
    with Image.open(BytesIO(raw)) as im:
        assert im.size == art.FORMATS[kind][1:]
        assert im.format == "PNG" and not im.getexif() and not im.info
    assert raw == art.asset(
        dict(DATA, direct_email="changed@example.org"), URL, "classico", kind
    )


@pytest.mark.parametrize("style", art.THEMES)
def test_complete_deterministic_zip(style):
    data = art.archive(DATA, URL, style)
    art._cached.cache_clear()
    assert data == art.archive(DATA, URL, style)
    with ZipFile(BytesIO(data)) as z:
        assert z.testzip() is None
        assert set(z.namelist()) == {k + ".png" for k in art.FORMATS} | {
            "firma.html",
            "link.txt",
            "testo.txt",
        }
        for k in ["firma.html", "link.txt", "testo.txt"]:
            assert URL.encode() in z.read(k)
            assert b"unused@example.org" not in z.read(k)
        assert b'href="https://qrfacile.it/c/' in z.read("firma.html")


def test_og_uses_published_data_and_rejects_stale_preview(live):
    key = art.version(DATA, URL)
    html = cards.public_card(SLUG, request=REQUEST).body.decode()
    assert "NONPUBBLICO" not in html and f"{URL}/social/{key}.png" in html
    assert "Prova &lt;Studio&gt;" in art.og(DATA, URL)
    image = ui.og_image(REQUEST, SLUG, key)
    assert (
        image.headers["cache-control"] == "no-store" and image.media_type == "image/png"
    )
    assert image.body == art.asset(DATA, URL, "classico", "link")
    live["published"] = dict(DATA, job_title="Nuovo")
    with pytest.raises(HTTPException) as e:
        ui.og_image(REQUEST, SLUG, key)
    assert e.value.status_code == 404
    assert f'content="{URL}"' in art.og(live["published"], URL)


@pytest.mark.parametrize("mode", ["delegate", "draft", "suspended"])
def test_owner_only(live, mode):
    if mode == "delegate":
        live["owner_user_id"] = 8
    elif mode == "draft":
        live["published"] = None
    else:
        live["suspended_at"] = 1
    for operation in (
        lambda: ui.dashboard(REQUEST, SLUG),
        lambda: ui.download(
            REQUEST, SLUG, "classico", "kit.zip", art.version(DATA, URL)
        ),
    ):
        with pytest.raises(HTTPException) as e:
            operation()
        assert e.value.status_code == 404


@pytest.mark.parametrize(
    "style,file",
    [
        ("missing", "post.png"),
        ("classico", "other.png"),
        ("studio", "../firma.html"),
        ("linea", "private.txt"),
    ],
)
def test_closed_asset_list(live, style, file):
    with pytest.raises(HTTPException) as e:
        ui.download(REQUEST, SLUG, style, file, art.version(DATA, URL))
    assert e.value.status_code == 404


def test_social_dashboard(live):
    html = ui.dashboard(REQUEST, SLUG).body.decode()
    assert "NONPUBBLICO" not in html and URL in html
    assert all(
        term in html
        for term in (
            "SmartCard Social",
            "Condividi",
            "Copia testo",
            "Copia link",
            "firma.html",
            "kit.zip",
        )
    )
    assert not any(
        term in html
        for term in ("facebook.com/", "api.whatsapp", "linkedin.com/", "instagram.com/")
    )
