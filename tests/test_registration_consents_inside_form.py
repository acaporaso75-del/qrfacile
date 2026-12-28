"""Il browser invia solo i campi dentro il modulo: i consensi obbligatori devono stare lì."""
from html.parser import HTMLParser

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from qrfacile_app import studio_register_routes, winery_register_routes


class SentFields(HTMLParser):
    def __init__(self, action):
        super().__init__()
        self.action, self.inside, self.names, self.boxes = action, False, set(), {}

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "form":
            self.inside = attrs.get("action") == self.action
        elif tag in ("input", "select", "textarea") and self.inside and attrs.get("name"):
            self.names.add(attrs["name"])
            if attrs.get("type") == "checkbox":
                self.boxes[attrs["name"]] = attrs

    def handle_endtag(self, tag):
        if tag == "form":
            self.inside = False


@pytest.mark.parametrize("module,path", [
    (studio_register_routes, "/register-studio"),
    (winery_register_routes, "/register-winery"),
])
def test_required_consents_are_sent_by_the_browser(module, path):
    app = FastAPI()
    app.include_router(module.router)
    page = TestClient(app).get(path)
    assert page.status_code == 200
    form = SentFields(path)
    form.feed(page.text)
    assert {"email", "password", "terms_accepted", "privacy_acknowledged"} <= form.names
    for name in ("terms_accepted", "privacy_acknowledged"):
        assert "required" in form.boxes[name] and form.boxes[name]["value"]
        assert "checked" not in form.boxes[name]
    assert page.text.count('name="terms_accepted"') == 1
