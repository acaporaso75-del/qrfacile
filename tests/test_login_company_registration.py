"""L'accesso propone la registrazione aziendale solo quando quella pagina esiste."""
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from qrfacile_app import auth_routes
from qrfacile_app.modules import switches


@pytest.mark.parametrize("enabled,links", [(True, 2), (False, 0)])
def test_company_links_follow_the_link_switch(monkeypatch, enabled, links):
    monkeypatch.setenv("CSRF_SECRET", "c" * 32)
    monkeypatch.setattr(switches, "is_enabled", lambda key: enabled and key == "link")
    app = FastAPI()
    app.include_router(auth_routes.router)
    page = TestClient(app).get("/login")
    assert page.status_code == 200
    assert page.text.count("/register-business") == links
    assert "{company_button}" not in page.text
    assert 'href="/register-winery"' in page.text and 'href="/register-studio"' in page.text
