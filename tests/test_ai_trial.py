import pytest
from fastapi import HTTPException

from qrfacile_app.ai_design import sample
from qrfacile_app.ai_sector import prepare
from qrfacile_app.ai_trial import ALLOWED, destination, display, url


@pytest.mark.parametrize("module", list(ALLOWED))
def test_guided(module):
    d = sample(module)
    prepare(d)
    d.update(guided=True, message="A <svg> & B", actions=[], answer="B")
    if ALLOWED[module]:
        d["actions"] = [["site", "Apri & leggi", "https://example.org/a?x=1&b=2"]]
    for i in range(3):
        page = display(
            module,
            {"prompt": d, "selected": i, "proposals": ["Forma", "Terra", "Orbita"]},
        )
        assert "A &lt;svg&gt; &amp; B" in page
        if ALLOWED[module]:
            assert 'href="https://example.org/a?x=1&amp;b=2"' in page
            assert "Apri &amp; leggi" in page
        else:
            assert "href=" not in page
        if module == "quiz":
            assert "Scelgo B</summary>Risposta corretta" in page


@pytest.mark.parametrize(
    "bad",
    [
        "javascript:alert(1)",
        "https://a.com@b.com",
        "http://example.org",
        "https://a.com\\abc",
        "https://a.com\n",
    ],
)
def test_url_rejected(bad):
    with pytest.raises(ValueError):
        destination("link", "site", bad + "x")


def test_contacts():
    assert destination("vcard", "call", "+39 12345678") == "tel:+3912345678"
    assert destination("link", "wa", "+39 12345678") == "https://wa.me/3912345678"
    assert destination("vcard", "mail", "test@example.org") == "mailto:test@example.org"
    for k in ("wine", "warehouse", "quiz"):
        with pytest.raises(ValueError):
            destination(k, "site", "https://example.org")


def test_staging_only(monkeypatch):
    BASE = "https://qr-test.tailtest.ts.net"
    monkeypatch.setenv("QRFACILE_PRIVATE_ORIGIN", BASE)
    monkeypatch.setenv("APP_BASE_URL", "https://example.org")
    with pytest.raises(HTTPException):
        url("link", "test")
    monkeypatch.setenv("APP_BASE_URL", BASE)
    assert url("link", "test") == BASE + "/prova-ai/link/test"
