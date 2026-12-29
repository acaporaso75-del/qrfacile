import errno
import runpy
import secrets
import socket
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from html.parser import HTMLParser
from io import BytesIO
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from unittest.mock import patch

import psycopg
import pytest
from fastapi import UploadFile
from PIL import Image
from passlib.hash import pbkdf2_sha256
import requests
import uvicorn
from psycopg import sql

from qrfacile_app import label_media_ui as routes
from qrfacile_app import media_labels


def upload(color, size=(40, 30)):
    data = BytesIO()
    Image.new("RGB", size, color).save(data, format="PNG")
    data.seek(0)
    return UploadFile(filename="etichetta.png", file=data)


@pytest.fixture
def label_database(local_test_database_url, tmp_path, monkeypatch):
    # The HTTP worker opens its own database connections. Give each test an isolated schema.
    schema = "label_test_" + secrets.token_hex(8)
    monkeypatch.setenv("DATABASE_URL", local_test_database_url)
    monkeypatch.setenv("PGOPTIONS", "-csearch_path=" + schema)
    monkeypatch.setenv("UPLOADS_DIR", str(tmp_path))
    with psycopg.connect(local_test_database_url, autocommit=True) as conn:
        conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
        try:
            seed_label(conn)
            yield conn
        finally:
            conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))


def seed_label(conn):
    conn.execute("""
        CREATE TABLE wineries(id int, name text, owner_user_id int);
        CREATE TABLE qr_wines(id int, wine_name text, vintage int, lot text, winery_id int NOT NULL);
        CREATE TABLE wine_labels(id int, winery_id int, wine_id int, qr_item_id int,
            label_type text, language text, title_override text, public_enabled bool,
            updated_at bigint, label_img_original text, label_img_optimized text, label_img_thumb text);
        INSERT INTO wineries VALUES (3, 'Cantina prova', 20);
        INSERT INTO qr_wines VALUES (7, 'Vino prova', 2025, 'QA', 3);
        INSERT INTO wine_labels(id, winery_id, wine_id) VALUES (9, 3, 7)
    """)


def test_label_owner_cannot_edit_media_of_another_winery(label_database):
    from fastapi import HTTPException
    from qrfacile_app.services.collaboration_access import require_label_permission

    label_database.execute("INSERT INTO wineries VALUES (4, 'Altra cantina', 30)")
    label_database.execute("UPDATE qr_wines SET winery_id=4 WHERE id=7")
    with pytest.raises(HTTPException) as denied:
        require_label_permission({"role": "winery", "id": 20}, 9, "media")
    assert denied.value.status_code == 404


@pytest.fixture
def label(label_database, monkeypatch):
    monkeypatch.setattr(routes, "require_any_role", lambda *args: {"role": "winery", "id": 20})
    monkeypatch.setattr(routes, "require_csrf_or_same_origin", lambda request: None)
    return label_database


def paths(conn):
    return conn.execute(
        "SELECT label_img_original,label_img_optimized,label_img_thumb FROM wine_labels WHERE id=9"
    ).fetchone()


def test_label_size_limit_before_image_decode(tmp_path, monkeypatch):
    sample = upload("red").file.getvalue()
    monkeypatch.setattr(media_labels, "MAX_ORIGINAL_BYTES", len(sample))
    monkeypatch.setenv("UPLOADS_DIR", str(tmp_path))
    for known_size in (True, False):
        stream = BytesIO(sample + b"extra")
        image = UploadFile(file=stream, size=len(sample) + 5 if known_size else None)
        with pytest.raises(media_labels.LabelImageInputError, match="File troppo grande"):
            media_labels.process_label_image(image, 3, 9)
        assert stream.tell() == (0 if known_size else len(sample) + 1)
        assert not list(tmp_path.iterdir())
    valid = UploadFile(file=BytesIO(sample), size=len(sample))
    assert len(media_labels.process_label_image(valid, 3, 9)) == 3


def test_upload_persists_three_previews_and_preserves_previous_files(label, tmp_path):
    previous = {}
    for color in ("red", "blue"):
        response = routes.label_image_upload(object(), 9, upload(color))
        assert response.status_code == 303
        current = paths(label)
        assert all(current) and len(set(current)) == 3
        assert set(previous).isdisjoint(current)
        page = routes.label_image_page(object(), 9).body.decode()
        for name, fmt in zip(current, ("JPEG", "JPEG", "WEBP"), strict=True):
            assert f'src="/uploads/{name}"' in page
            with Image.open(tmp_path / name) as image:
                assert image.format == fmt
                image.load()
        assert {name: (tmp_path / name).read_bytes() for name in previous} == previous
        previous = {name: (tmp_path / name).read_bytes() for name in current}


@pytest.mark.parametrize("fail_at", [1, 2, 3])
def test_full_disk_preserves_legacy_label_and_database(label, tmp_path, monkeypatch, fail_at):
    legacy = tuple(f"labels/3/9/{name}" for name in ("original.jpg", "optimized.jpg", "thumb.webp"))
    for name in legacy:
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (30, 20), "red").save(path)
    label.execute("UPDATE wine_labels SET label_img_original=%s,label_img_optimized=%s,label_img_thumb=%s", legacy)
    label.commit()
    originals = {name: (tmp_path / name).read_bytes() for name in legacy}
    save = Image.Image.save
    calls = 0

    def fail_write(image, target, *args, **kwargs):
        nonlocal calls
        calls += 1
        if calls == fail_at:
            if isinstance(target, (str, Path)):
                Path(target).write_bytes(b"partial")
            else:
                target.write(b"partial")
            raise OSError(errno.ENOSPC, "disk full")
        return save(image, target, *args, **kwargs)

    request_file = upload("blue")
    monkeypatch.setattr(Image.Image, "save", fail_write)
    response = routes.label_image_upload(object(), 9, request_file)
    assert response.status_code == 303
    error = parse_qs(urlsplit(response.headers["location"]).query)["err"][0]
    assert "spazio" in error.lower()
    assert error in routes.label_image_page(object(), 9, err=error).body.decode()
    assert paths(label) == legacy
    assert {p.relative_to(tmp_path).as_posix(): p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()} == originals


class PreviewImages(HTMLParser):
    def __init__(self):
        super().__init__()
        self.paths = []

    def handle_starttag(self, tag, attrs):
        if tag == "img":
            src = dict(attrs).get("src", "")
            if src.startswith("/uploads/"):
                self.paths.append(src)


@pytest.fixture
def local_app(tmp_path, monkeypatch):
    # Use the normal application entry point with a fresh static mount for this test.
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        url = f"http://127.0.0.1:{sock.getsockname()[1]}"
        monkeypatch.setenv("APP_BASE_URL", url)
        monkeypatch.setenv("APP_ROOT", str(tmp_path))
        (tmp_path / "static").mkdir()
        monkeypatch.setenv("UPLOADS_DIR", str(tmp_path))
        app_path = Path(routes.__file__).with_name("main.py")
        app = runpy.run_path(str(app_path))["app"]
        server = uvicorn.Server(uvicorn.Config(app, lifespan="off", access_log=False, log_level="error"))
        worker = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        worker.start()
        try:
            deadline = time.monotonic() + 10
            while not server.started and worker.is_alive() and time.monotonic() < deadline:
                time.sleep(0.02)
            assert server.started
            yield url
        finally:
            server.should_exit = True
            worker.join(timeout=10)
            assert not worker.is_alive()


@pytest.fixture
def media_users(label_database):
    conn = label_database
    conn.execute("""
        CREATE TABLE users(id int, email text, pass_hash text, role text,
            email_verified bool, email_verification_required bool);
        CREATE TABLE sessions(token text, user_id int, created_at bigint);
        CREATE TABLE login_failures(identity_hash text, client_ip text, created_at bigint);
    """)
    return conn


def test_studio_media_permission_changes_in_same_session(media_users, local_app, tmp_path):
    conn = media_users
    conn.execute("""
        CREATE TABLE studio_clients(studio_user_id int, winery_id int,
            can_view bool, can_edit bool, can_create bool);
        CREATE TABLE label_collaborators(collaborator_user_id int, wine_label_id int,
            active bool, can_view bool, can_edit bool, can_media bool, can_export bool);
        INSERT INTO studio_clients VALUES (21, 3, true, true, true);
        INSERT INTO label_collaborators VALUES (21, 9, true, true, true, false, false);
    """)
    password = secrets.token_urlsafe(16)
    conn.execute("INSERT INTO users VALUES (21, %s, %s, 'studio', true, false)",
                 ("studio@example.invalid", pbkdf2_sha256.hash(password)))
    page_path = "/app/label/9/image"
    url = local_app + page_path
    with requests.Session() as client:
        client.trust_env = False
        login = client.post(local_app + "/login",
                            data={"email": "studio@example.invalid", "password": password, "next": page_path},
                            allow_redirects=False, timeout=10)
        assert login.status_code == 303 and login.headers["Location"] == page_path

        def send_image():
            return client.post(url, headers={"Origin": local_app},
                               files={"image": ("qa.png", upload("blue").file, "image/png")},
                               allow_redirects=False, timeout=10)

        def snapshot():
            files = {f.name: f.read_bytes() for f in (tmp_path / "labels").rglob("*") if f.is_file()}
            return paths(conn), files

        page = client.get(url, timeout=10)
        assert page.status_code == 200 and 'type="file"' not in page.text
        assert "permesso sulle immagini" in page.text
        assert send_image().status_code == 403
        assert snapshot() == ((None, None, None), {})

        conn.execute("UPDATE label_collaborators SET can_media=true")
        page = client.get(url, timeout=10)
        assert page.status_code == 200 and 'type="file"' in page.text
        assert send_image().status_code == 303
        saved = snapshot()
        assert all(saved[0]) and len(saved[1]) == 3

        conn.execute("UPDATE studio_clients SET can_edit=false")
        page = client.get(url, timeout=10)
        assert page.status_code == 200 and 'type="file"' not in page.text
        previews = PreviewImages()
        previews.feed(page.text)
        assert sorted(previews.paths) == sorted("/uploads/" + path for path in saved[0])
        assert send_image().status_code == 403
        assert snapshot() == saved

        conn.execute("UPDATE studio_clients SET can_edit=true")
        conn.execute("UPDATE label_collaborators SET active=false")
        assert client.get(url, allow_redirects=False, timeout=10).status_code == 403
        assert send_image().status_code == 403
        assert snapshot() == saved


def test_full_disk_during_concurrent_label_upload(media_users, local_app, tmp_path):
    conn = media_users
    password = secrets.token_urlsafe(16)
    conn.execute("INSERT INTO users VALUES (20, %s, %s, 'winery', true, false)",
                 ("qa@example.invalid", pbkdf2_sha256.hash(password)))
    page_path = "/app/label/9/image"
    url = local_app + page_path
    with requests.Session() as client, requests.Session() as other:
        client.trust_env = other.trust_env = False
        login = client.post(local_app + "/login",
                            data={"email": "qa@example.invalid", "password": password, "next": page_path},
                            allow_redirects=False, timeout=10)
        assert login.status_code == 303 and login.headers["Location"] == page_path
        other.cookies.update(client.cookies)

        def send(session, color):
            response = session.post(url, headers={"Origin": local_app},
                                    files={"image": ("qa.png", upload(color).file, "image/png")},
                                    allow_redirects=False, timeout=40)
            assert response.status_code == 303
            location = urlsplit(response.headers["Location"])
            assert location.path == page_path
            return parse_qs(location.query)

        def snapshot():
            return {f.relative_to(tmp_path).as_posix(): f.read_bytes()
                    for f in (tmp_path / "labels").rglob("*") if f.is_file()}

        assert send(client, "green") == {"msg": ["Caricato"]}
        sync = media_labels.os.fsync
        for fail_at in (1, 2, 3):
            before = snapshot()
            paused, release = threading.Event(), threading.Event()
            calls = 0

            def delayed_failure(fd):
                nonlocal calls
                # Only the first upload runs until it reaches the selected file.
                if not paused.is_set():
                    calls += 1
                    if calls == fail_at:
                        paused.set()
                        assert release.wait(25)
                        raise OSError(errno.ENOSPC, "disk full")
                sync(fd)

            with patch.object(media_labels, "os", wraps=media_labels.os) as storage_os:
                storage_os.fsync.side_effect = delayed_failure
                with ThreadPoolExecutor(max_workers=1) as pool:
                    pending = pool.submit(send, other, "red")
                    try:
                        assert paused.wait(10)
                        assert send(client, "blue") == {"msg": ["Caricato"]}
                        committed = paths(conn)
                    finally:
                        release.set()
                    assert pending.result(timeout=15) == {
                        "err": ["Spazio insufficiente per salvare la nuova immagine. Riprova più tardi o chiedi aiuto dalla pagina Assistenza."]
                    }
            assert paths(conn) == committed and len(set(committed)) == 3
            assert set(before).isdisjoint(committed)
            after = snapshot()
            assert set(after) == set(before).union(committed)
            assert all(after[path] == data for path, data in before.items())
            page = client.get(url, timeout=10)
            assert page.status_code == 200
            previews = PreviewImages()
            previews.feed(page.text)
            assert sorted(previews.paths) == sorted("/uploads/" + path for path in committed)
            for path in committed:
                asset = client.get(local_app + "/uploads/" + path, timeout=10)
                assert asset.status_code == 200 and asset.content == after[path]
                with Image.open(BytesIO(asset.content)) as image:
                    red, green, blue = image.convert("RGB").getpixel((0, 0))
                    assert blue > 230 and max(red, green) < 20


def test_authenticated_label_upload_through_http(media_users, local_app, tmp_path, monkeypatch):
    conn = media_users
    password = secrets.token_urlsafe(16)
    conn.execute("INSERT INTO users VALUES (20, %s, %s, 'winery', true, false)",
                 ("qa@example.invalid", pbkdf2_sha256.hash(password)))
    page_path = "/app/label/9/image"
    with requests.Session() as client:
        client.trust_env = False
        anonymous = client.get(local_app + page_path, allow_redirects=False, timeout=10)
        assert anonymous.status_code == 303 and anonymous.headers["Location"].startswith("/login")
        login = client.post(local_app + "/login",
                            data={"email": "qa@example.invalid", "password": password, "next": page_path},
                            allow_redirects=False, timeout=10)
        assert login.status_code == 303 and login.headers["Location"] == page_path
        assert client.get(local_app + page_path, timeout=10).status_code == 200
        previous = {}
        for color, size, expected_sizes in (
            ("red", (40, 30), [(40, 30)] * 3),
            ("blue", (2100, 4), [(2100, 4), (1600, 3), (420, 1)]),
        ):
            response = client.post(local_app + page_path, headers={"Origin": local_app},
                                   files={"image": ("qa.png", upload(color, size).file, "image/png")},
                                   allow_redirects=False, timeout=10)
            assert response.status_code == 303
            location = response.headers["Location"]
            assert urlsplit(location).path == page_path and parse_qs(urlsplit(location).query)["msg"] == ["Caricato"]
            page = client.get(local_app + location, timeout=10)
            assert page.status_code == 200
            previews = PreviewImages()
            previews.feed(page.text)
            current = paths(conn)
            assert all(current) and len(set(current)) == 3
            assert sorted(previews.paths) == sorted("/uploads/" + path for path in current)
            assert set(previous).isdisjoint(previews.paths)
            blobs = {}
            for path, fmt, expected_size in zip(current, ("JPEG", "JPEG", "WEBP"), expected_sizes, strict=True):
                url_path = "/uploads/" + path
                asset = client.get(local_app + url_path, timeout=10)
                assert asset.status_code == 200 and int(asset.headers["Content-Length"]) == len(asset.content)
                with Image.open(BytesIO(asset.content)) as image:
                    assert image.format == fmt
                    assert image.size == expected_size
                    r, _, b = image.convert("RGB").getpixel((0, 0))
                    assert (r > b) == (color == "red")
                blobs[url_path] = asset.content
            for path, original in previous.items():
                asset = client.get(local_app + path, timeout=10)
                assert asset.status_code == 200 and asset.content == original
            previous = blobs

        # A filesystem can report ENOSPC on the last fsync, after encoding succeeded.
        original_fsync = media_labels.os.fsync
        completed_syncs = []

        def fail_final_sync(fd):
            if len(completed_syncs) == 2:
                raise OSError(errno.ENOSPC, "disk full")
            original_fsync(fd)
            completed_syncs.append(fd)

        media_dir = tmp_path / "labels" / "3" / "9"
        files_before = {path.name: path.read_bytes() for path in media_dir.iterdir()}
        with patch.object(media_labels, "os", wraps=media_labels.os) as storage_os:
            storage_os.fsync.side_effect = fail_final_sync
            response = client.post(local_app + page_path, headers={"Origin": local_app},
                                   files={"image": ("qa.png", upload("green").file, "image/png")},
                                   allow_redirects=False, timeout=10)
            assert storage_os.fsync.call_count == 3
        assert response.status_code == 303
        location = urlsplit(response.headers["Location"])
        assert location.path == page_path
        assert parse_qs(location.query) == {"err": ["Spazio insufficiente per salvare la nuova immagine. Riprova più tardi o chiedi aiuto dalla pagina Assistenza."]}
        page = client.get(local_app + response.headers["Location"], timeout=10)
        assert page.status_code == 200 and parse_qs(location.query)["err"][0] in page.text
        previews = PreviewImages()
        previews.feed(page.text)
        assert sorted(previews.paths) == sorted(previous)
        assert paths(conn) == current
        assert {path.name: path.read_bytes() for path in media_dir.iterdir()} == files_before
        for path, content in previous.items():
            asset = client.get(local_app + path, timeout=10)
            assert asset.status_code == 200 and asset.content == content

        for fmt, extension in (("PNG", "png"), ("JPEG", "jpeg")):
            stream = BytesIO()
            Image.new("RGB", (480, 320), "green").save(stream, format=fmt)
            data = stream.getvalue()
            truncated = data[:len(data) * 3 // 4]
            with Image.open(BytesIO(truncated)) as header:
                assert header.format == fmt
            response = client.post(
                local_app + page_path, headers={"Origin": local_app},
                files={"image": (f"qa.{extension}", truncated, f"image/{extension}")},
                allow_redirects=False, timeout=10,
            )
            assert response.status_code == 303
            page = client.get(local_app + response.headers["Location"], timeout=10)
            assert page.status_code == 200 and "Immagine incompleta o danneggiata" in page.text
            previews = PreviewImages()
            previews.feed(page.text)
            assert sorted(previews.paths) == sorted(previous)
            assert paths(conn) == current
            assert {path.name: path.read_bytes() for path in media_dir.iterdir()} == files_before

        with monkeypatch.context() as settings:
            settings.setattr(media_labels, "MAX_ORIGINAL_BYTES", 32)
            for content, expected in (
                (b"", "File vuoto"),
                (b"scheda tecnica", "Formato immagine non valido"),
                (upload("blue").file.read(), "File troppo grande"),
            ):
                response = client.post(local_app + page_path, headers={"Origin": local_app},
                                       files={"image": ("qa.png", content, "image/png")},
                                       allow_redirects=False, timeout=10)
                assert response.status_code == 303
                location = response.headers["Location"]
                assert urlsplit(location).path == page_path
                assert expected in parse_qs(urlsplit(location).query)["err"][0]
                page = client.get(local_app + location, timeout=10)
                assert page.status_code == 200 and expected in page.text
        assert paths(conn) == current
        assert {path.name: path.read_bytes() for path in media_dir.iterdir()} == files_before
