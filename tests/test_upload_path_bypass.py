"""Private upload folders stay closed however the request path is spelled."""

import asyncio
import time
from contextlib import contextmanager
from urllib.parse import quote, unquote

import pytest
from fastapi import FastAPI, HTTPException
from psycopg.adapt import PyFormat, Transformer

from qrfacile_app import auth_core, main, uploads_routes
from qrfacile_app.services import storage

SECRET = b"private synthetic file"
PUBLIC = b"public synthetic file"
PRIVATE_FILES = (
    "modules/link/1/abc.pdf",
    "wine_assets/7/front/original.png",
    "labels/11/91/v1-original.jpg",
)
PUBLIC_FILES = (
    "logo.png",
    "logo cantina.png",
    "caffè/perché à la crème.png",
    "sconto 50%.png",
    "sconto%20estate.png",
    "a+b & c #1?.png",
    "modules.png",
    "modules-guida/foto.png",
    "archivio/modules/foto.png",
)
CONTROL_BYTES = [*range(0x20), 0x7F]


class Cursor:
    """Converts parameters with the real psycopg code, which refuses NUL bytes."""

    def __init__(self, queries):
        self.queries = queries

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def execute(self, sql, params):
        self.queries.append(params)
        Transformer().dump_sequence(params, [PyFormat.AUTO] * len(params))

    def fetchone(self):
        return {"winery_id": 11, "status": "bozza", "img_thumb": None, "img_optimized": None}


@pytest.fixture(params=["mount", "fallback"])
def site(request, tmp_path, monkeypatch):
    root = tmp_path.resolve()
    for name in PRIVATE_FILES:
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_bytes(SECRET)
    queries = []

    def anonymous(request):
        raise HTTPException(303, headers={"Location": "/login?expired=1"})

    @contextmanager
    def fake_pg():
        class Connection:
            def cursor(self, **kwargs):
                return Cursor(queries)

        yield Connection()

    monkeypatch.setattr(storage, "get_uploads_dir", lambda: root)
    monkeypatch.setattr(uploads_routes, "pg", fake_pg)
    monkeypatch.setattr(auth_core, "get_current_user", anonymous)
    app = FastAPI()
    app.middleware("http")(main._private_module_files)
    if request.param == "mount":
        app.mount("/uploads", uploads_routes.VersionedUploadStaticFiles(directory=root))
    else:
        app.include_router(uploads_routes.router)

    def fetch(raw_path, method="GET", host="testserver"):
        """Send the path exactly as written: HTTP clients would tidy it up first."""
        sent = []

        requests = iter([True])

        async def receive():
            if not next(requests, False):
                await asyncio.Event().wait()  # a connected client sends nothing more
            return {"type": "http.request", "body": b"", "more_body": False}

        async def send(message):
            sent.append(message)

        scope = {
            "type": "http", "method": method, "scheme": "http", "http_version": "1.1",
            "path": unquote(raw_path), "raw_path": raw_path.encode("ascii"), "query_string": b"",
            "root_path": "", "headers": [(b"host", host.encode())],
            "server": ("testserver", 80), "client": ("t", 1),
        }
        asyncio.run(app(scope, receive, send))
        body = b"".join(m.get("body", b"") for m in sent if m["type"] == "http.response.body")
        return sent[0]["status"], body

    fetch.root = root
    fetch.queries = queries
    return fetch


def _twice(text):
    return quote("".join(f"%{ord(char):02X}" for char in text), safe="")


def _spellings(name):
    top, rest = name.split("/", 1)
    return {
        "plain": f"/uploads/{name}",
        "double slash": f"/uploads//{name}",
        "many slashes": f"/uploads////{name.replace('/', '///')}",
        "encoded slash": f"/uploads/%2F{name}",
        "encoded inner slash": f"/uploads/{name.replace('/', '%2F')}",
        "backslash": f"/uploads/%5C{name}",
        "inner backslash": f"/uploads/{name.replace('/', '%5C')}",
        "dot": f"/uploads/./{name}",
        "encoded dot": f"/uploads/%2E/{name}",
        "inner dot": f"/uploads/{top}/./{rest}",
        "dot dot": f"/uploads/x/../{name}",
        "encoded dot dot": f"/uploads/x/%2E%2E/{name}",
        "backslash dot dot": f"/uploads/x%5C..%5C{name}",
        "question mark": f"/uploads/x%3F/../{name}",
        "hash": f"/uploads/x%23/../{name}",
        "upper case": f"/uploads/{top.upper()}/{rest}",
        "mixed case after slash": f"/uploads//{top.title()}/{rest}",
        "encoded letter": f"/uploads/%{ord(top[0]):02X}{name[1:]}",
        "leading space": f"/uploads/%20{name}",
        "leading no-break space": f"/uploads/%C2%A0{name}",
        "blank segment and prefix": f"/uploads/%20/uploads/{name}",
        "trailing dot": f"/uploads/{top}./{rest}",
        "trailing space": f"/uploads/{top}%20/{rest}",
        "repeated prefix": f"/uploads//uploads/{name}",
        "encoded twice": f"/uploads/{_twice(top)}/{rest}",
        "slash encoded twice": f"/uploads/%252F{name}",
        "dot dot encoded twice": f"/uploads/x/%252E%252E/{name}",
        "encoded three times": f"/uploads/%25252F{name}",
    }


@pytest.mark.parametrize("method", ["GET", "HEAD"])
@pytest.mark.parametrize("name", PRIVATE_FILES)
@pytest.mark.parametrize("spelling", _spellings("modules/x"))
def test_private_files_resist_every_spelling(site, name, spelling, method):
    status, body = site(_spellings(name)[spelling], method)
    assert status in (403, 404), spelling
    assert SECRET not in body


@pytest.mark.parametrize("host", ["testserver/x?", "testserver?", "testserver#"])
def test_host_header_does_not_open_module_files(site, host):
    status, body = site("/uploads/modules/link/1/abc.pdf", host=host)
    assert 400 <= status < 500
    assert SECRET not in body


@pytest.mark.parametrize("method", ["GET", "HEAD"])
@pytest.mark.parametrize("byte", CONTROL_BYTES, ids=lambda byte: f"{byte:02X}")
def test_control_bytes_are_a_clean_client_error(site, byte, method):
    code = f"%{byte:02X}"
    for path in (f"wine_assets/7/{code}/thumb.webp", f"wine_assets/7/front/thumb{code}.webp",
                 f"labels/11/91/{code}", f"modules{code}/link/1/abc.pdf", f"{code}logo.png", f"logo.png{code}",
                 f"wine_assets/7/%25{byte:02X}/thumb.webp"):
        status, body = site("/uploads/" + path, method)
        assert status == 404, path
        assert SECRET not in body
    assert site.queries == [], "un percorso non valido non deve arrivare al database"


def test_endless_encoding_is_refused(site):
    assert site("/uploads/%" + "25" * 20000 + "2Fmodules/link/1/abc.pdf")[0] == 404


def test_long_names_are_checked_in_linear_time():
    name = "." * 200_000 + "x/foto.png"
    started = time.perf_counter()
    assert uploads_routes.canonical_upload_path(name) == name
    assert time.perf_counter() - started < 1


@pytest.mark.parametrize("name", PUBLIC_FILES)
def test_public_files_keep_working(site, name):
    target = site.root / name
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(PUBLIC)
    except OSError:
        pytest.skip("nome non ammesso da questo file system")
    assert site("/uploads/" + quote(name)) == (200, PUBLIC)
    assert site("/uploads/" + quote(name), "HEAD")[0] == 200
    assert site("/uploads//" + quote(name)) == (200, PUBLIC)


def test_module_guard_is_active_in_the_real_app():
    assert any(item.kwargs.get("dispatch") is main._private_module_files for item in main.app.user_middleware)
