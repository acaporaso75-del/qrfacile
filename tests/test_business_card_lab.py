import pytest

from qrfacile_app.business_card import STYLE, clean_profile, vcard


def test_vcard_no_bare_cr_in_note():
    raw = vcard(
        {"first_name": "Test", "last_name": "Lab", "description": "a\rb\r\nc\nd"}
    )
    assert "NOTE:a\\nb\\nc\\nd\r\n" in raw
    assert "\r" not in raw.replace("\r\n", "")


def test_invalid_contact_urls():
    with pytest.raises(ValueError):
        clean_profile(
            {
                "first_name": "Ada",
                "last_name": "Lab",
                "website": "https://invalid.test:xyz",
            }
        )


def test_mobile_language_targets():
    assert "min-height:44px" in STYLE.split("main>nav a.action{")[1].split("}")[0]
