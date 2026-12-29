import io
import os
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from fastapi import HTTPException
from PIL import Image

from qrfacile_app import business_card_ui as ui
from qrfacile_app.business_card import (
    TEMPLATES,
    clean_profile,
    image_data,
    render_profile,
)
from qrfacile_app.business_card_press import press_pdf
from qrfacile_app.showcase import gallery
from qrfacile_app.smartcard_trial import hero
from qrfacile_app.ui_shell import _sidebar

PROFILE = {"first_name": "Èlia", "last_name": "Prova", "company": "Azienda"}
URL = "https://example.org/c/" + "a" * 24


def test_feature_switch():
    with patch.dict(os.environ, QRFACILE_VCARD_PILOT="1", QRFACILE_VCARD_CUSTOMERS="0"):
        assert ui.available("admin") and not ui.available("winery")
        os.environ["QRFACILE_VCARD_CUSTOMERS"] = "1"
        assert (
            ui.available("winery")
            and ui.available("studio")
            and ui.available("business")
            and not ui.available("collaborator")
            and not ui.available("other")
        )
        os.environ["QRFACILE_VCARD_PILOT"] = "0"
        assert not ui.available("winery")


@pytest.mark.parametrize("customers,allowed", [("1", True), ("0", False)])
def test_companies_open_cards_once_customers_are_admitted(customers, allowed):
    seen = []
    request = SimpleNamespace(state=SimpleNamespace(_cards_verified=True))
    env = dict(QRFACILE_VCARD_PILOT="1", QRFACILE_VCARD_CUSTOMERS=customers, CSRF_SECRET="x" * 32)
    with patch.dict(os.environ, env), patch(
        "qrfacile_app.auth_core.require_any_role",
        lambda request, roles: seen.append(roles) or {"id": 9, "role": "business"},
    ):
        assert ui.owner(request) == 9
        assert ("business" in seen[0]) is allowed
        assert ("/app/business-cards" in _sidebar("business", "", {"generic": 0})) is allowed


def test_public_pages_send_companies_to_their_own_registration(monkeypatch):
    monkeypatch.setattr("qrfacile_app.modules.switches.is_enabled", lambda key: True)
    assert gallery("vcard", "").split('id="sample-vcard"')[1].split("</article>")[0].count("/register-business") == 1
    assert "/register-business" in hero()


def test_style_validation():
    assert clean_profile(PROFILE)["template"] == "classico"
    with pytest.raises(ValueError):
        clean_profile(dict(PROFILE, template="<script>"))


@pytest.mark.parametrize("style", TEMPLATES)
def test_print_with_logo(style):
    buf = io.BytesIO()
    Image.new("RGBA", (540, 200), "#186154").save(buf, "PNG")
    data = dict(
        PROFILE, logo=image_data(buf.getvalue()), template=style, accent="#123456"
    )
    assert "#123456" in render_profile(data, "/v")
    pdf = press_pdf(data, URL)
    assert pdf.startswith(b"%PDF") and b"/TrimBox" in pdf and b"/BleedBox" in pdf
    assert b"/DeviceCMYK" in pdf and b"/FontFile2" in pdf


def test_no_silent_truncation():
    with pytest.raises(ValueError, match="Abbrevia"):
        press_pdf(dict(PROFILE, last_name="W" * 95), URL)
    with pytest.raises(ValueError, match="Caratteri"):
        press_pdf(dict(PROFILE, last_name="😀"), URL)


@pytest.mark.parametrize(
    "owner,suspended,published",
    [(1, True, PROFILE), (2, False, PROFILE), (1, False, None)],
)
def test_pdf_is_private_and_active_only(owner, suspended, published):
    row = {"owner_user_id": owner, "suspended_at": suspended, "published": published}
    with (
        patch.object(ui, "owner", return_value=1),
        patch.object(ui, "card_row", return_value=row),
        pytest.raises(HTTPException) as exc,
    ):
        ui.print_card(None, "a" * 24)
    assert exc.value.status_code == 404


def test_print_ignores_draft():
    row = {
        "owner_user_id": 1,
        "suspended_at": None,
        "published": PROFILE,
        "draft": {"first_name": "Unpublished"},
    }
    with (
        patch.object(ui, "owner", return_value=1),
        patch.object(ui, "card_row", return_value=row),
        patch.object(ui, "public_url", return_value=URL),
        patch(
            "qrfacile_app.business_card_press.press_pdf", return_value=b"pdf"
        ) as export,
    ):
        assert ui.print_card(None, "a" * 24).body == b"pdf"
        export.assert_called_once_with(PROFILE, URL)


def test_collaborator_pairing_is_scoped():
    with patch.dict(os.environ, CSRF_SECRET=os.urandom(24).hex()):
        assert ui.collaborator_code(1) != ui.collaborator_code(2)
        assert len(ui.collaborator_code(1)) == 16
        assert ui.collaborator_code(1) == ui.collaborator_code(1)


def test_full_width_address_below_qr():
    data = dict(
        PROFILE,
        address="Via delle Cantine Storiche, 22",
        postal_code="12345",
        city="Cittadella",
    )
    assert press_pdf(data, URL).startswith(b"%PDF")
