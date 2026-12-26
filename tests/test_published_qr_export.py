"""Vertical modules reuse the owner-only QR export in all common formats."""
from __future__ import annotations

from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from qrfacile_app import export_qr_ui
from qrfacile_app.modules import private_editor, qr_files
from qrfacile_app.modules.events.export_ui import event_qr_file
from qrfacile_app.modules.quiz.export_ui import quiz_qr_file
from qrfacile_app.modules.warehouse.export_ui import warehouse_qr_file
from tests.test_event_drafts import _row as event_row, events_area  # noqa: F401 - existing author fixture
from tests.test_menu_qr_export import _request
from tests.test_quiz_drafts import _row as quiz_row, quiz_area  # noqa: F401 - existing author fixture
from tests.test_warehouse_drafts import _row as warehouse_row, warehouse_area  # noqa: F401 - existing author fixture


@pytest.fixture(params=[
    pytest.param(("quiz_area", quiz_row, quiz_qr_file, "quiz", "q"), id="quiz"),
    pytest.param(("events_area", event_row, event_qr_file, "events", "a"), id="events"),
    pytest.param(
        ("warehouse_area", warehouse_row, warehouse_qr_file, "warehouse", "app/warehouse/qr"), id="warehouse",
    ),
])
def export_case(request, monkeypatch):
    fixture, new_row, download, module, prefix = request.param
    area = request.getfixturevalue(fixture)
    monkeypatch.setattr(qr_files, "pg", private_editor.pg)
    row = {**new_row(), "status": "attiva"}
    area.cursor.fetchone.return_value = row
    return SimpleNamespace(
        area=area, row=row, download=download, module=module, prefix=prefix,
        connection=area.conn if module == "quiz" else area.connection,
    )


def test_published_qr_downloads_from_configured_origin(export_case, monkeypatch):
    seen = []
    monkeypatch.setattr(export_qr_ui, "_qr_png", lambda url, *_: seen.append(url) or b"png")
    monkeypatch.setattr(export_qr_ui, "_qr_svg", lambda url: seen.append(url) or b"<svg/>")
    monkeypatch.setattr(export_qr_ui, "_qr_pdf_a4", lambda url, *_: seen.append(url) or b"%PDF-")
    request = _request("https://module.example.test")
    slug = export_case.row["slug"]
    for fmt, media in (("png", "image/png"), ("svg", "image/svg+xml"), ("pdf", "application/pdf")):
        response = export_case.download(request, 42, fmt)
        assert response.status_code == 200 and response.media_type == media
        filename = f"qrfacile-{export_case.module}-{slug}.{fmt}"
        assert response.headers["content-disposition"] == f'attachment; filename="{filename}"'
        assert response.headers["cache-control"] == "no-store"
    assert seen == [f"https://module.example.test/{export_case.prefix}/{slug}"] * 3
    for call in export_case.area.cursor.execute.call_args_list:
        sql, params = call.args
        assert sql.strip().startswith("SELECT")
        assert "owner_user_id=%s AND module=%s AND qr_type=%s AND status='attiva'" in sql
        assert params == (42, 11, export_case.module, export_case.module)
    export_case.connection.commit.assert_not_called()


@pytest.mark.parametrize("changes", [
    None, {"status": "bozza"}, {"status": "sospesa"}, {"payload": {}}, {"slug": ""},
])
def test_invalid_or_unpublished_row_is_not_printable(export_case, changes):
    export_case.area.cursor.fetchone.return_value = {**export_case.row, **changes} if changes else None
    with pytest.raises(HTTPException) as missing:
        export_case.download(_request(), 42, "png")
    assert missing.value.status_code == 404


def test_other_owner_is_filtered_and_disabled_module_is_not_looked_up(export_case):
    export_area = export_case.area
    export_area.state["owner"] = 12
    export_area.cursor.fetchone.return_value = None
    with pytest.raises(HTTPException) as other:
        export_case.download(_request(), 42, "png")
    assert other.value.status_code == 404
    assert export_area.cursor.execute.call_args.args[1] == (42, 12, export_case.module, export_case.module)

    export_area.state["enabled"] = False
    export_area.cursor.reset_mock()
    with pytest.raises(HTTPException) as disabled:
        export_case.download(_request(), 42, "png")
    assert disabled.value.status_code == 404
    export_area.cursor.execute.assert_not_called()


def test_without_configured_origin_does_not_fall_back_to_request_host(export_case):
    with pytest.raises(HTTPException) as unavailable:
        export_case.download(_request(""), 42, "png")
    assert unavailable.value.status_code == 503
