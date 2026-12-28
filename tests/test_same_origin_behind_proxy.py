"""Il browser è in https, il proxy parla con l'app in http: i moduli del sito devono passare."""
import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from qrfacile_app.csrf_core import require_csrf_or_same_origin

HOST = "www.qrfacile.example"


def _send(headers, seen="http"):
    app = FastAPI()

    @app.post("/modulo")
    def form(request: Request):
        require_csrf_or_same_origin(request)
        return {}

    return TestClient(app, base_url=f"{seen}://{HOST}").post("/modulo", headers=headers).status_code


@pytest.mark.parametrize("headers,seen", [
    ({"origin": f"https://{HOST}"}, "http"),
    ({"referer": f"https://{HOST}/app/start"}, "http"),
    ({"origin": f"http://{HOST}"}, "http"),
    ({"origin": f"https://{HOST}"}, "https"),
    ({"referer": f"https://{HOST}/app/start"}, "https"),
])
def test_forms_of_the_site_are_accepted(headers, seen):
    assert _send(headers, seen) == 200


@pytest.mark.parametrize("headers,seen", [
    ({}, "http"),
    ({"origin": "null"}, "http"),
    ({"origin": "https://altro.example"}, "http"),
    ({"origin": f"https://{HOST}.altro.example"}, "http"),
    ({"origin": f"https://{HOST}:8443"}, "http"),
    ({"referer": f"https://{HOST}.altro.example/app"}, "http"),
    ({"origin": "https://altro.example", "referer": f"https://{HOST}/app"}, "http"),
    ({"origin": f"http://{HOST}"}, "https"),
    ({"referer": f"http://{HOST}/app"}, "https"),
])
def test_everything_else_is_refused(headers, seen):
    assert _send(headers, seen) == 403
