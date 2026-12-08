"""The owner can check saved content before publishing a Link QR."""
from __future__ import annotations

import asyncio
import io
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from fastapi import HTTPException
from PIL import Image
from reportlab.pdfgen.canvas import Canvas

from qrfacile_app.modules.content_types import minipage, pdf
from qrfacile_app.modules.link import app_ui


@pytest.fixture
def owned_link(monkeypatch):
    user = {"id": 1, "email": "owner@example.test", "role": "business"}
    request = SimpleNamespace(
        app=SimpleNamespace(state=SimpleNamespace(app_base_url="https://app.example.test")),
        url=SimpleNamespace(scheme="https"),
        headers={},
    )
    monkeypatch.setattr(app_ui, "require_any_role", lambda *a, **k: user)
    monkeypatch.setattr(app_ui.switches, "migration_applied", lambda: True)
    monkeypatch.setattr(app_ui.switches, "is_enabled", lambda key: key == "link")
    monkeypatch.setattr(app_ui, "csrf_input", lambda request: "")

    def prepare(payload, *, status="bozza", owner=1):
        row = {
            "id": 42, "slug": "LINK42", "title": "Listino", "owner_user_id": owner,
            "status": status, "payload": payload, "stats_level": "none",
        }
        cursor = SimpleNamespace(execute=Mock(), fetchone=lambda: row)
        conn = SimpleNamespace(cursor=lambda **_: nullcontext(cursor))
        monkeypatch.setattr(app_ui, "pg", lambda: nullcontext(conn))
        return request, cursor

    return prepare


@pytest.fixture
def render_detail(owned_link):
    def render(payload, **state):
        request, cursor = owned_link(payload, **state)
        response = app_ui.link_detail(request, 42)
        cursor.execute.assert_called_once()
        assert cursor.execute.call_args.args[0].strip().startswith("SELECT")
        return response.body.decode()

    return render


def test_draft_links_directly_to_its_saved_destination(render_detail):
    html = render_detail({"type": "link", "content": {
        "link": {"url": "https://listino.example.test/?a=1&b=2"},
    }})
    assert (
        'href="https://listino.example.test/?a=1&amp;b=2" target="_blank" '
        'rel="noopener noreferrer">Apri il link salvato</a>'
    ) in html
    assert "chi lo scansiona non può ancora aprirlo" in html
    assert 'href="/d/LINK42"' not in html
    assert "https://app.example.test/d/LINK42" in html


@pytest.mark.parametrize("payload", [
    {"type": "link", "content": {}},
    {"type": "link", "content": {"link": {"url": "non è un indirizzo"}}},
    {"type": "pdf", "content": {"link": {"url": "https://old.example.test/"}}},
])
def test_empty_invalid_or_inactive_destination_has_no_draft_preview(render_detail, payload):
    html = render_detail(payload)
    assert "Apri il link salvato" not in html
    assert 'href="/d/LINK42"' not in html


def test_published_qr_keeps_its_public_test_link(render_detail):
    html = render_detail({"url": "https://listino.example.test/"}, status="attiva")
    assert 'href="/d/LINK42"' in html
    assert "Prova il QR" in html
    assert "Apri il link salvato" not in html


def test_other_account_cannot_see_the_draft_preview(render_detail):
    with pytest.raises(HTTPException) as exc:
        render_detail({"url": "https://listino.example.test/"}, owner=2)
    assert exc.value.status_code == 403


@pytest.fixture
def saved_pdf(tmp_path, monkeypatch):
    monkeypatch.setattr(pdf, "get_uploads_dir", lambda: tmp_path)
    relative = "modules/link/42/listino.pdf"
    path = tmp_path / relative
    path.parent.mkdir(parents=True)
    document = Canvas(str(path))
    document.drawString(40, 750, "Listino di prova")
    document.save()
    return {"type": "pdf", "content": {"pdf": {"file": relative, "name": "listino.pdf"}}}, path


def test_draft_pdf_is_previewed_inline_from_the_private_area(owned_link, render_detail, saved_pdf):
    payload, path = saved_pdf
    html = render_detail(payload)
    assert 'href="/app/link/42/preview.pdf"' in html
    assert "Anteprima del PDF" in html
    assert 'href="/d/LINK42"' not in html

    request, cursor = owned_link(payload)
    response = app_ui.link_pdf_preview(request, 42)
    assert response.media_type == "application/pdf"
    assert response.headers["content-disposition"] == 'inline; filename="listino.pdf"'
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["x-content-type-options"] == "nosniff"
    cursor.execute.assert_called_once()
    assert cursor.execute.call_args.args[0].strip().startswith("SELECT")

    assert _file_body(response) == path.read_bytes()


def _file_body(response):
    messages = []

    async def send(message):
        messages.append(message)

    async def receive():
        return {"type": "http.request"}

    asyncio.run(response({"type": "http", "method": "GET", "headers": []}, receive, send))
    assert messages[0]["status"] == 200
    return b"".join(m.get("body", b"") for m in messages)


@pytest.mark.parametrize(("status", "kind", "file_override"), [
    ("attiva", "pdf", None),
    ("sospesa", "pdf", None),
    ("bozza", "link", None),
    ("bozza", "pdf", "modules/link/42/mancante.pdf"),
])
def test_pdf_preview_requires_a_saved_current_draft(owned_link, saved_pdf, status, kind, file_override):
    payload, _ = saved_pdf
    payload["type"] = kind
    if file_override is not None:
        payload["content"]["pdf"]["file"] = file_override
    request, _ = owned_link(payload, status=status)
    with pytest.raises(HTTPException) as exc:
        app_ui.link_pdf_preview(request, 42)
    assert exc.value.status_code == 404


def test_other_account_cannot_open_a_draft_pdf(owned_link, saved_pdf):
    payload, _ = saved_pdf
    request, _ = owned_link(payload, owner=2)
    with pytest.raises(HTTPException) as exc:
        app_ui.link_pdf_preview(request, 42)
    assert exc.value.status_code == 403


def test_draft_pdf_preview_cannot_read_the_file_of_another_qr(owned_link, saved_pdf, tmp_path):
    payload, path = saved_pdf
    other_file = "modules/link/99/altro.pdf"
    other_path = tmp_path / other_file
    other_path.parent.mkdir(parents=True)
    other_path.write_bytes(path.read_bytes())
    payload["content"]["pdf"]["file"] = other_file
    request, _ = owned_link(payload)
    with pytest.raises(HTTPException) as exc:
        app_ui.link_pdf_preview(request, 42)
    assert exc.value.status_code == 404


@pytest.fixture
def saved_mini_page(tmp_path, monkeypatch):
    monkeypatch.setattr(minipage, "get_uploads_dir", lambda: tmp_path)
    image = io.BytesIO()
    Image.new("RGB", (16, 16), "white").save(image, format="PNG")
    image.seek(0)
    content = minipage.MiniPageType().parse(
        {
            "minipage_title": "Bottega di prova",
            "minipage_text": "Offerta <primavera>",
            "minipage_button_kind_1": "site",
            "minipage_button_value_1": "https://listino.example.test/",
        },
        {"minipage_logo": SimpleNamespace(filename="logo.png", file=image)},
        None,
        qr_item_id=42,
    )
    return {"type": "minipage", "content": {"minipage": content}}, tmp_path / content["logo"]


def test_draft_mini_page_previews_its_content_and_logo_privately(owned_link, render_detail, saved_mini_page):
    payload, path = saved_mini_page
    html = render_detail(payload)
    assert 'href="/app/link/42/preview"' in html
    assert "Anteprima della mini-pagina" in html
    assert 'href="/d/LINK42"' not in html

    request, cursor = owned_link(payload)
    preview = app_ui.link_minipage_preview(request, 42)
    body = preview.body.decode()
    assert preview.headers["cache-control"] == "no-store"
    assert preview.headers["referrer-policy"] == "no-referrer"
    assert "Anteprima privata" in body and "Bottega di prova" in body
    assert "Offerta &lt;primavera&gt;" in body
    assert 'href="https://listino.example.test/"' in body
    assert 'src="/app/link/42/preview/logo"' in body
    assert "/d/LINK42/logo" not in body and "/segnala/" not in body
    cursor.execute.assert_called_once()
    assert cursor.execute.call_args.args[0].strip().startswith("SELECT")

    request, cursor = owned_link(payload)
    logo = app_ui.link_minipage_preview_logo(request, 42)
    assert logo.media_type == "image/png"
    assert logo.headers["cache-control"] == "no-store"
    assert _file_body(logo) == path.read_bytes()
    cursor.execute.assert_called_once()
    assert cursor.execute.call_args.args[0].strip().startswith("SELECT")

    public = minipage.MiniPageType().public_response(payload["content"]["minipage"], slug="LINK42")
    assert 'src="/d/LINK42/logo"' in public.body.decode()
    assert "/segnala/LINK42" in public.body.decode()
    assert "/app/link/42/preview" not in public.body.decode()


@pytest.mark.parametrize(("status", "kind", "owner", "code"), [
    ("bozza", "minipage", 2, 403),
    ("attiva", "minipage", 1, 404),
    ("sospesa", "minipage", 1, 404),
    ("bozza", "link", 1, 404),
])
def test_mini_page_and_logo_require_ownership_and_the_current_draft(owned_link, saved_mini_page, status, kind, owner, code):
    payload, _ = saved_mini_page
    payload["type"] = kind
    for read in (app_ui.link_minipage_preview, app_ui.link_minipage_preview_logo):
        request, _ = owned_link(payload, status=status, owner=owner)
        with pytest.raises(HTTPException) as exc:
            read(request, 42)
        assert exc.value.status_code == code


def test_mini_page_preview_cannot_read_the_logo_of_another_qr(owned_link, saved_mini_page, tmp_path):
    payload, path = saved_mini_page
    other_logo = "modules/link/99/altro-logo.png"
    other_path = tmp_path / other_logo
    other_path.parent.mkdir(parents=True)
    other_path.write_bytes(path.read_bytes())
    payload["content"]["minipage"]["logo"] = other_logo
    request, _ = owned_link(payload)
    with pytest.raises(HTTPException) as exc:
        app_ui.link_minipage_preview_logo(request, 42)
    assert exc.value.status_code == 404
