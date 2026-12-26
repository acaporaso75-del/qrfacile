"""The owner can check saved content before publishing a Link QR."""
from __future__ import annotations

import asyncio
import io
import json
from contextlib import asynccontextmanager, nullcontext
from tempfile import SpooledTemporaryFile
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit
from unittest.mock import Mock

import pytest
from fastapi import HTTPException
from PIL import Image
from reportlab.pdfgen.canvas import Canvas
from starlette.datastructures import FormData, UploadFile

from qrfacile_app.modules import public as resolver
from qrfacile_app.modules.content_types import gallery, minipage, pdf
from qrfacile_app.modules.link import app_ui
from tests.test_module_public_resolver import REQUEST, _install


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
            "module": "link", "qr_type": "external",
        }
        cursor = SimpleNamespace(execute=Mock(), fetchone=lambda: row)
        conn = SimpleNamespace(cursor=lambda **_: nullcontext(cursor), rollback=Mock(), commit=Mock())
        cursor.connection = conn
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
    assert 'action="/app/link/42/status"' in html and ">Pubblica</button>" in html
    assert "Compila il contenuto</a>" not in html


@pytest.mark.parametrize("kind", ["link", "pdf", "minipage", "gallery"])
def test_incomplete_draft_guides_to_its_editor_instead_of_publication(render_detail, kind):
    html = render_detail({"type": kind, "content": {}})
    assert f'href="#link-edit-{kind}">Compila il contenuto</a>' in html
    assert f'<summary id="link-edit-{kind}"' in html
    assert 'action="/app/link/42/status"' not in html
    assert ">Pubblica</button>" not in html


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
    assert "Metti in bozza" in html and "Compila il contenuto</a>" not in html


def test_link_pages_keep_the_full_qr_title_and_address_with_wrap_classes(owned_link, monkeypatch):
    request, cursor = owned_link({"type": "link", "content": {"link": {"url": "https://listino.example.test/"}}})
    row = cursor.fetchone()
    title = "VetrinaDiProva" * 5 + "Listino"
    row["title"] = title
    cursor.fetchall = lambda: [row]
    monkeypatch.setattr(app_ui, "_accepted", lambda *_: True)

    listing = app_ui.link_list(request).body.decode()
    assert f'<a class="linkQrTitle" href="/app/link/42"><b>{title}</b></a>' in listing
    detail = app_ui.link_detail(request, 42).body.decode()
    assert f'<h2 class="h2 linkQrTitle" style="margin:0">{title}</h2>' in detail
    assert '<code class="linkQrAddress">https://app.example.test/d/LINK42</code>' in detail
    assert '<div class="linkQrInfo">' in detail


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

    async def read_response():
        request_delivered = False
        response_complete = asyncio.Event()

        async def send(message):
            messages.append(message)
            if message["type"] == "http.response.body" and not message.get("more_body", False):
                response_complete.set()

        async def receive():
            nonlocal request_delivered
            if not request_delivered:
                request_delivered = True
                return {"type": "http.request", "body": b"", "more_body": False}
            # Do not keep returning requests while FileResponse streams the body.
            await response_complete.wait()
            return {"type": "http.disconnect"}

        scope = {"type": "http", "method": "GET", "headers": []}
        await asyncio.wait_for(response(scope, receive, send), timeout=5)
        assert response_complete.is_set()

    asyncio.run(read_response())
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


def test_mini_page_keeps_long_title_and_text_wrappable_in_both_views():
    title = "BottegaColleAlto" * 5
    description = "InformazioniSullaBottega" * 12
    content = {"title": title, "text": description, "buttons": []}
    mini_page = minipage.MiniPageType()
    for response in (
        mini_page.draft_response(content, qr_item_id=42),
        mini_page.public_response(content, slug="LINK42"),
    ):
        html = response.body.decode()
        assert f"<h1>{title}</h1>" in html
        assert f'<p class="text">{description}</p>' in html
        assert "overflow-wrap:anywhere" in html


@pytest.fixture
def saved_gallery(tmp_path, monkeypatch):
    monkeypatch.setattr(gallery, "get_uploads_dir", lambda: tmp_path)
    image = io.BytesIO()
    Image.new("RGB", (16, 16), "white").save(image, format="PNG")
    image.seek(0)
    content = gallery.GalleryType().parse(
        {"gallery_title": "Vetrina di prova", "gallery_text": "Offerta <primavera>",
         "gallery_video_1": "https://video.example.test/1"},
        {"gallery_image_1": SimpleNamespace(filename="foto.png", file=image)},
        None,
        qr_item_id=42,
    )
    return {"type": "gallery", "content": {"gallery": content}}, tmp_path / content["images"][0]


def test_draft_gallery_previews_the_saved_photo_and_video_link(owned_link, render_detail, saved_gallery):
    payload, path = saved_gallery
    preview_url = "/app/link/42/preview/gallery"
    html = render_detail(payload)
    assert f'href="{preview_url}"' in html and "Anteprima della galleria" in html
    assert 'href="/d/LINK42"' not in html

    request, cursor = owned_link(payload)
    preview = app_ui.link_gallery_preview(request, 42)
    body = preview.body.decode()
    assert preview.status_code == 200 and preview.headers["cache-control"] == "no-store"
    assert preview.headers["referrer-policy"] == "no-referrer"
    assert "Anteprima privata" in body and "Vetrina di prova" in body
    assert "Offerta &lt;primavera&gt;" in body and 'href="https://video.example.test/1"' in body
    assert f'src="{preview_url}/img-1"' in body and 'alt="Foto 1 di Vetrina di prova"' in body
    assert "/uploads/" not in body and "/d/LINK42" not in body and "<iframe" not in body
    assert 'href="/app/link/42">Torna alla bozza' in body
    cursor.execute.assert_called_once()
    assert cursor.execute.call_args.args[0].strip().startswith("SELECT")

    request, cursor = owned_link(payload)
    photo = app_ui.link_gallery_preview_image(request, 42, "img-1")
    assert photo.media_type == "image/png" and photo.headers["cache-control"] == "no-store"
    assert _file_body(photo) == path.read_bytes()
    cursor.execute.assert_called_once()
    assert cursor.execute.call_args.args[0].strip().startswith("SELECT")

    public = gallery.GalleryType().public_response(payload["content"]["gallery"], slug="LINK42").body.decode()
    assert 'src="/d/LINK42/a/img-1"' in public and preview_url not in public


@pytest.mark.parametrize(("status", "kind", "owner", "code"), [
    ("bozza", "gallery", 2, 403),
    ("attiva", "gallery", 1, 404),
    ("sospesa", "gallery", 1, 404),
    ("bozza", "link", 1, 404),
])
def test_gallery_preview_and_photo_require_ownership_and_the_current_draft(owned_link, saved_gallery, status, kind, owner, code):
    payload, _ = saved_gallery
    payload["type"] = kind
    request, _ = owned_link(payload, status=status, owner=owner)
    with pytest.raises(HTTPException) as page_error:
        app_ui.link_gallery_preview(request, 42)
    with pytest.raises(HTTPException) as photo_error:
        app_ui.link_gallery_preview_image(request, 42, "img-1")
    assert page_error.value.status_code == photo_error.value.status_code == code


def test_gallery_preview_rejects_an_unknown_or_unrelated_photo(owned_link, saved_gallery, tmp_path):
    payload, path = saved_gallery
    request, _ = owned_link(payload)
    with pytest.raises(HTTPException) as unknown:
        app_ui.link_gallery_preview_image(request, 42, "img-2")
    assert unknown.value.status_code == 404

    other_path = tmp_path / "modules/link/99/altro.png"
    other_path.parent.mkdir(parents=True)
    other_path.write_bytes(path.read_bytes())
    payload["content"]["gallery"]["images"][0] = "modules/link/99/altro.png"
    with pytest.raises(HTTPException) as unrelated:
        app_ui.link_gallery_preview_image(request, 42, "img-1")
    assert unrelated.value.status_code == 404


@pytest.fixture
def editable_link(owned_link, monkeypatch, tmp_path):
    monkeypatch.setattr(app_ui, "_accepted", lambda *_: True)
    monkeypatch.setattr(app_ui, "require_csrf_or_same_origin", lambda *_: None)
    monkeypatch.setattr(app_ui, "get_uploads_dir", lambda: tmp_path)

    def prepare(payload, *, status="attiva"):
        request, cursor = owned_link(payload, status=status)
        row = cursor.fetchone()
        _install(monkeypatch, {row["slug"]: row})

        def persist(sql, params):
            if sql.startswith("UPDATE qr_items SET payload"):
                row["payload"] = json.loads(params[0])

        cursor.execute.side_effect = persist

        def save(**fields):
            @asynccontextmanager
            async def form():
                yield {"type": "gallery", "gallery_title": "Galleria di prova", **fields}

            request.form = form
            response = asyncio.run(app_ui.link_content_post(request, row["id"]))
            assert response.status_code == 303
            assert urlsplit(response.headers["location"]).path == "/app/link/42"
            return parse_qs(urlsplit(response.headers["location"]).query)

        return request, cursor, cursor.connection, row, save

    return prepare


@pytest.mark.parametrize("title, expected", [("Bottega di prova", "msg"), ("", "err")])
def test_minipage_save_closes_multipart_logo_on_success_and_error(editable_link, monkeypatch, tmp_path, title, expected):
    monkeypatch.setattr(minipage, "get_uploads_dir", lambda: tmp_path)
    request, _, _, _, _ = editable_link({"type": "minipage", "content": {}}, status="bozza")
    with SpooledTemporaryFile() as file:
        Image.new("RGB", (16, 16), "white").save(file, format="PNG")
        file.seek(0)
        multipart = FormData({
            "type": "minipage", "minipage_title": title,
            "minipage_logo": UploadFile(file, filename="logo-prova.png"),
        })

        @asynccontextmanager
        async def form():
            try:
                yield multipart
            finally:
                await multipart.close()

        request.form = form
        response = asyncio.run(app_ui.link_content_post(request, 42))
        assert response.status_code == 303
        assert expected in parse_qs(urlsplit(response.headers["location"]).query)
        assert file.closed


@pytest.mark.parametrize("empty_file", [False, True])
def test_draft_with_unavailable_pdf_cannot_be_previewed_or_published(editable_link, saved_pdf, empty_file):
    payload, path = saved_pdf
    missing = path.with_name("indisponibile.pdf")
    if empty_file:
        missing.write_bytes(b"")
    payload["content"]["pdf"]["file"] = "modules/link/42/indisponibile.pdf"

    request, cursor, connection, row, _ = editable_link(payload, status="bozza")
    html = app_ui.link_detail(request, 42).body.decode()
    assert "Il PDF salvato non è disponibile. Caricalo di nuovo." in html
    assert 'href="#link-edit-pdf"' in html
    assert 'href="/app/link/42/preview.pdf"' not in html and ">Pubblica</button>" not in html
    with pytest.raises(HTTPException) as unavailable:
        app_ui.link_pdf_preview(request, 42)
    assert unavailable.value.status_code == 404

    result = app_ui.link_status_post(request, 42, status="attiva")
    query = parse_qs(urlsplit(result.headers["location"]).query)
    assert query == {"err": ["Il PDF salvato non è disponibile. Caricalo di nuovo."]}
    assert row["status"] == "bozza" and payload == row["payload"]
    connection.commit.assert_not_called()
    connection.rollback.assert_called_once()
    assert all(call.args[0].strip().startswith("SELECT") for call in cursor.execute.call_args_list)


@pytest.mark.parametrize("empty_file", [False, True])
def test_draft_gallery_with_unavailable_photo_requires_recovery_before_publication(editable_link, saved_gallery, empty_file):
    payload, photo = saved_gallery
    payload["content"]["gallery"]["images"][0] = "modules/link/42/indisponibile.png"
    if empty_file:
        photo.with_name("indisponibile.png").write_bytes(b"")
    request, cursor, connection, row, _ = editable_link(payload, status="bozza")
    html = app_ui.link_detail(request, 42).body.decode()
    assert "La foto 1 non è disponibile" in html and 'href="#link-edit-gallery"' in html
    assert 'href="/app/link/42/preview/gallery"' not in html and ">Pubblica</button>" not in html
    with pytest.raises(HTTPException) as unavailable:
        app_ui.link_gallery_preview(request, 42)
    assert unavailable.value.status_code == 404

    refused = app_ui.link_status_post(request, 42, status="attiva")
    err = parse_qs(urlsplit(refused.headers["location"]).query)["err"][0]
    assert "La foto 1 non è disponibile" in err
    assert row["status"] == "bozza" and row["payload"] == payload
    connection.rollback.assert_called_once()
    connection.commit.assert_not_called()
    assert all(call.args[0].strip().startswith("SELECT") for call in cursor.execute.call_args_list)


def test_published_link_keeps_its_destination_until_new_gallery_is_complete(editable_link):
    destination = "https://listino.example.test/"
    payload = {"type": "link", "content": {"link": {"url": destination}}}
    _, cursor, connection, row, save = editable_link(payload)

    result = save()
    assert "err" in result and "Il QR resta pubblicato" in result["err"][0]
    assert row["payload"] == payload and row["status"] == "attiva"
    connection.rollback.assert_called_once()
    connection.commit.assert_not_called()
    cursor.execute.assert_called_once()
    assert "FOR UPDATE" in cursor.execute.call_args.args[0]
    prior = resolver.resolve_module_qr(REQUEST, "LINK42")
    assert prior.status_code == 302 and prior.headers["location"] == destination

    assert "msg" in save(gallery_video_1="https://video.example.test/1")
    updated = resolver.resolve_module_qr(REQUEST, "LINK42")
    assert updated.status_code == 200 and "Galleria di prova" in updated.body.decode()
    assert row["id"] == 42 and row["slug"] == "LINK42" and row["status"] == "attiva"
    assert row["payload"]["content"]["link"]["url"] == destination
    connection.commit.assert_called_once()


def test_active_gallery_cannot_remove_its_last_photo_without_a_replacement(editable_link, saved_gallery):
    payload, photo = saved_gallery
    payload["content"]["gallery"]["videos"] = []
    _, cursor, connection, row, save = editable_link(payload)

    assert "err" in save(gallery_remove_1="on")
    connection.commit.assert_not_called()
    cursor.execute.assert_called_once()
    assert row["payload"] == payload and photo.is_file()
    response = resolver.module_asset(REQUEST, "LINK42", "img-1")
    assert response.status_code == 200 and _file_body(response) == photo.read_bytes()


def test_incomplete_gallery_draft_can_be_saved_but_not_published(editable_link):
    request, cursor, connection, row, save = editable_link({}, status="bozza")

    assert "msg" in save()
    assert row["status"] == "bozza" and row["payload"]["type"] == "gallery"
    connection.commit.assert_called_once()

    publish = app_ui.link_status_post(request, 42, status="attiva")
    assert "err=" in publish.headers["location"]
    connection.rollback.assert_called_once()
    connection.commit.assert_called_once()
    assert "FOR UPDATE" in cursor.execute.call_args.args[0]
    assert resolver.resolve_module_qr(REQUEST, "LINK42").status_code == 404
