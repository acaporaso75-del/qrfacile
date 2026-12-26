"""Published Menu downloads use the shared QR formats and canonical origin."""
from __future__ import annotations

from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from qrfacile_app import export_qr_ui
from qrfacile_app.modules import private_editor, qr_files
from qrfacile_app.modules.link import app_ui as link_ui
from qrfacile_app.modules.menu import export_ui
from tests.test_link_draft_preview import owned_link  # noqa: F401 - existing Link fixture
from tests.test_menu_drafts import _row, menu_area  # noqa: F401 - existing Menu fixture


def _request(origin="https://menu.example.test"):
    return SimpleNamespace(
        app=SimpleNamespace(state=SimpleNamespace(app_base_url=origin)),
        headers={"host": "other.example.test"},
        url=SimpleNamespace(scheme="https"),
    )


@pytest.fixture
def export_area(menu_area, monkeypatch):
    monkeypatch.setattr(qr_files, "pg", private_editor.pg)
    menu_area.cursor.fetchone.return_value = {**_row(), "status": "attiva"}
    return menu_area


def test_menu_downloads_three_formats_from_configured_origin(export_area, monkeypatch):
    seen = []
    monkeypatch.setattr(export_qr_ui, "_qr_png", lambda url, *args: seen.append((url, args)) or b"png")
    monkeypatch.setattr(export_qr_ui, "_qr_svg", lambda url: seen.append((url, ())) or b"<svg/>")
    monkeypatch.setattr(export_qr_ui, "_qr_pdf_a4", lambda url, *args: seen.append((url, args)) or b"%PDF-")
    for fmt, media in (("png", "image/png"), ("svg", "image/svg+xml"), ("pdf", "application/pdf")):
        response = export_ui.menu_qr_file(_request(), 42, fmt)
        assert response.status_code == 200 and response.media_type == media
        assert response.headers["content-disposition"] == f'attachment; filename="qrfacile-menu-MENUDEMO.{fmt}"'
        assert response.headers["cache-control"] == "no-store"
    assert seen == [
        ("https://menu.example.test/r/MENUDEMO", (30, 600)),
        ("https://menu.example.test/r/MENUDEMO", ()),
        ("https://menu.example.test/r/MENUDEMO", (30, 600)),
    ]
    for call in export_area.cursor.execute.call_args_list:
        sql, params = call.args
        assert sql.strip().startswith("SELECT")
        assert "owner_user_id=%s AND module=%s AND qr_type=%s AND status='attiva'" in sql
        assert params == (42, 11, "menu", "menu")
    export_area.connection.commit.assert_not_called()


@pytest.mark.parametrize("origin", ["", "ftp://menu.example.test", "https://menu.example.test/?a=b",
                                    "https://menu.example.test#"])
def test_menu_does_not_export_with_absent_or_invalid_origin(export_area, origin):
    with pytest.raises(HTTPException) as unavailable:
        export_ui.menu_qr_file(_request(origin), 42, "png")
    assert unavailable.value.status_code == 503


@pytest.mark.parametrize("row", [None, {**_row(), "status": "bozza"}, {**_row(), "status": "attiva", "slug": ""}])
def test_menu_does_not_export_private_or_invalid_record(export_area, row):
    export_area.cursor.fetchone.return_value = row
    with pytest.raises(HTTPException) as missing:
        export_ui.menu_qr_file(_request(), 42, "png")
    assert missing.value.status_code == 404
    export_area.connection.commit.assert_not_called()


def test_disabled_menu_has_no_download(export_area):
    export_area.state["enabled"] = False
    with pytest.raises(HTTPException) as missing:
        export_ui.menu_qr_file(_request(), 42, "png")
    assert missing.value.status_code == 404
    export_area.cursor.execute.assert_not_called()


def test_menu_rejects_unknown_export_format_without_a_lookup(export_area):
    with pytest.raises(HTTPException) as missing:
        export_ui.menu_qr_file(_request(), 42, "zip")
    assert missing.value.status_code == 404
    export_area.cursor.execute.assert_not_called()


def test_existing_link_png_keeps_its_url_and_filename(owned_link):
    request, _ = owned_link({"type": "link", "content": {"link": {"url": "https://listino.example.test/"}}})
    response = link_ui.link_qr_file(request, 42, "png")
    assert response.body == export_qr_ui._qr_png("https://app.example.test/d/LINK42", 30, 600)
    assert response.headers["content-disposition"] == 'attachment; filename="qrfacile-link-LINK42.png"'
