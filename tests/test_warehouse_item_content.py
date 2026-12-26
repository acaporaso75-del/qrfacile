"""Local item editor does not publish barcodes, stock or any visitor page."""
from __future__ import annotations

import re
from copy import deepcopy

import pytest

from qrfacile_app.modules.content_types import CONTENT_TYPES, ContentError
from qrfacile_app.modules.content_types.warehouse_item import WarehouseItemType
from qrfacile_app.modules.registry import MODULES


@pytest.fixture
def item():
    return WarehouseItemType()


def _form():
    return {
        "warehouse_title": "  Fascette per spedizione  ",
        "warehouse_code": " 0007-ab ",
        "warehouse_location": "Zona A  /  Scaffale 3",
        "warehouse_note": "Scatola blu",
    }


def test_internal_code_stays_text_and_stock_fields_are_not_imported(item):
    fields = {**_form(), "warehouse_stock": "120", "ean": "8000000000000"}
    content = item.parse(fields, {}, None, qr_item_id=0)
    assert content == {"title": "Fascette per spedizione", "code": "0007-ab",
                       "location": "Zona A / Scaffale 3", "note": "Scatola blu"}
    assert item.is_complete(content)


@pytest.mark.parametrize(("updates", "message"), [
    ({"warehouse_title": " "}, "nome dell’articolo"),
    ({"warehouse_code": ""}, "codice interno"),
    ({"warehouse_code": "0" * 49}, "al massimo 48 caratteri"),
    ({"warehouse_location": "A" * 81}, "al massimo 80 caratteri"),
    ({"warehouse_note": "Scaffale\x00"}, "carattere non valido"),
])
def test_server_rejects_missing_or_overlong_item_fields(item, updates, message):
    with pytest.raises(ContentError, match=message):
        item.parse({**_form(), **updates}, {}, None, qr_item_id=0)


def test_optional_fields_are_not_required_and_do_not_create_empty_details(item):
    content = item.parse({"warehouse_title": "Fascette", "warehouse_code": "0007-A"}, {}, None, qr_item_id=0)
    preview = item.draft_response(content, return_href="/app/warehouse/new").body.decode()
    assert "0007-A" in preview and "Scaffale o zona" not in preview and "Indicazione per ritrovarlo" not in preview


def test_editor_retains_raw_fields_and_has_a_label_for_each_input(item):
    fields = {**_form(), "warehouse_code": ""}
    html = item.editor_html(item.editor_values(fields))
    ids = re.findall(r'<input[^>]*\bid="([^"]+)"', html)
    labels = set(re.findall(r'<label for="([^"]+)"', html))
    assert len(set(ids)) == len(ids) == 4 and set(ids) == labels
    assert 'value="Zona A  /  Scaffale 3"' in html and 'value="Scatola blu"' in html
    assert "Codice interno (obbligatorio)" in html and "Scaffale o zona (facoltativo)" in html


def test_item_preview_is_private_and_escapes_all_values(item):
    fields = {**_form(), "warehouse_note": "<b>Scatola blu</b>"}
    content = item.parse(fields, {}, None, qr_item_id=0)
    before = deepcopy(content)
    preview = item.draft_response(content, return_href="/app/warehouse/10")
    html = preview.body.decode()
    assert "Anteprima privata" in html and "<h1>Fascette per spedizione</h1>" in html
    assert html.index("0007-ab") < html.index("Zona A / Scaffale 3") < html.index("&lt;b&gt;Scatola blu&lt;/b&gt;")
    assert "<b>Scatola blu</b>" not in html and "<script" not in html
    assert 'href="/app/warehouse/10"' in html
    assert preview.headers["cache-control"] == "no-store" and preview.headers["x-robots-tag"] == "noindex"
    assert "set-cookie" not in preview.headers and content == before


def test_item_has_no_anonymous_renderer_and_cannot_reuse_link_content_slot(item):
    assert item.key not in CONTENT_TYPES and "warehouse" not in MODULES
    assert not hasattr(item, "public_response")
    content = {"title": "Fascette", "code": " ", "location": "Scaffale 3"}
    assert not item.is_complete(content)
    with pytest.raises(ContentError, match="Completa la scheda"):
        item.draft_response(content, return_href="/app/warehouse/new")
