"""Small standard-library HTTP ASGI helper for local module flow tests."""
import asyncio
import re
from types import SimpleNamespace
from urllib.parse import urlencode

from qrfacile_app.auth_core import COOKIE
from qrfacile_app.csrf_core import CSRF_FIELD


def request(app, target, *, actor="owner-fixture", fields=None):
    path, _, query = target.partition("?")
    headers = [(b"host", b"browser.example.test")]
    if actor is not None:
        headers.append((b"cookie", f"{COOKIE}={actor}".encode()))
    if fields is not None:
        headers.append((b"content-type", b"application/x-www-form-urlencoded"))
    scope = {
        "type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "scheme": "https",
        "method": "POST" if fields is not None else "GET", "path": path, "raw_path": path.encode(),
        "root_path": "", "query_string": query.encode(), "headers": headers,
        "server": ("browser.example.test", 443), "client": ("127.0.0.1", 1),
    }
    messages = []

    async def receive():
        return {"type": "http.request", "body": urlencode(fields or {}).encode(), "more_body": False}

    async def send(message):
        messages.append(message)

    asyncio.run(app(scope, receive, send))
    return SimpleNamespace(status=messages[0]["status"], headers=dict(messages[0]["headers"]),
                           body=b"".join(message.get("body", b"") for message in messages[1:]))


def form_csrf(page, action):
    assert page.status == 200
    marker = f'action="{action}"'
    html = page.body.decode()
    assert marker in html
    form = html.split(marker, 1)[1].split("</form>", 1)[0]
    match = re.search(r'name="csrf_token" value="([a-f0-9]{64})"', form)
    assert match is not None
    return {CSRF_FIELD: match.group(1)}
