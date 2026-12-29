"""Ogni ruolo riceve solo proposte che puo' portare a termine: vini nella grafica AI e inviti aperti da un'azienda."""
from datetime import datetime, timedelta, timezone

import pytest
from fastapi import HTTPException, Request

from qrfacile_app import ai_bindings, invitations_ui

WINE_PAGES = ('href="/app/new-wine"', 'href="/app/new-wine-master"')


def request_of(role):
    request = Request({"type": "http", "method": "GET", "scheme": "http", "path": "/", "server": ("testserver", 80),
                       "query_string": b"", "headers": []})
    request.state._auth_user = {"id": 23, "role": role, "email": "chi@example.invalid"}
    return request


@pytest.mark.parametrize("role, offered", [("winery", True), ("studio", True), ("collaborator", True), ("admin", True), ("business", False)])
def test_the_wine_graphic_offers_new_wines_only_to_who_can_open_them(monkeypatch, role, offered):
    monkeypatch.setattr(ai_bindings, "production", lambda: False)
    _, guide = ai_bindings.steps(request_of(role), None, "wine", 23)
    for link in WINE_PAGES:
        assert (link in guide) is offered
    assert ("account cantina, studio o collaboratore" in guide) is not offered


def test_the_other_modules_stay_open_to_a_company(monkeypatch):
    monkeypatch.setattr(ai_bindings, "production", lambda: False)
    _, guide = ai_bindings.steps(request_of("business"), None, "menu", 23)
    assert 'href="/app/menu/new"' in guide


def invite(kind):
    return {"id": 7, "status": "pending", "invite_type": kind, "invitee_email": "chi@example.invalid", "inviter_email": "chi.invita@example.invalid",
            "winery_name": "Cantina Prova", "permissions_json": {"can_view": True}, "expires_at": datetime.now(timezone.utc) + timedelta(days=1)}


@pytest.fixture
def landing(monkeypatch):
    monkeypatch.setattr(invitations_ui, "csrf_input", lambda _request: "")

    def show(role, kind):
        request = request_of(role)
        monkeypatch.setattr(invitations_ui, "get_current_user", lambda _request: request.state._auth_user)
        return invitations_ui._landing(request, invite(kind), None)
    return show


@pytest.mark.parametrize("kind, needed", [("studio", "studio o collaboratore"), ("collaborator", "studio o collaboratore"), ("label", "studio o collaboratore"),
                                          ("wine", "studio o collaboratore"), ("winery", "cantina")])
def test_an_invited_company_reads_which_account_is_needed(landing, kind, needed):
    response = landing("business", kind)
    html = response.body.decode()
    assert response.status_code == 200
    assert f"Questo invito richiede un account {needed}." in html
    assert "/app/invite/decide" not in html
    assert 'action="/logout"' in html


@pytest.mark.parametrize("role", ["studio", "winery", "admin"])
def test_the_others_still_answer_the_invitation(landing, role):
    html = landing(role, "studio").body.decode()
    assert html.count("/app/invite/decide") == 2 and "richiede un account" not in html


def test_the_invitation_centre_still_refuses_a_company_but_explains(monkeypatch):
    def forbidden(_request, _roles):
        raise HTTPException(403, "Accesso non autorizzato")

    request = request_of("business")
    monkeypatch.setattr(invitations_ui, "require_any_role", forbidden)
    monkeypatch.setattr(invitations_ui, "get_current_user", lambda _request: request.state._auth_user)
    response = invitations_ui.invitation_center(request)
    html = response.body.decode()
    assert response.status_code == 403
    assert "account studio o collaboratore" in html and 'action="/logout"' in html


@pytest.mark.parametrize("role, code", [("studio", 403), ("business", 303)])
def test_every_other_refusal_is_unchanged(monkeypatch, role, code):
    def refused(_request, _roles):
        raise HTTPException(code)

    request = request_of(role)
    monkeypatch.setattr(invitations_ui, "require_any_role", refused)
    monkeypatch.setattr(invitations_ui, "get_current_user", lambda _request: request.state._auth_user)
    with pytest.raises(HTTPException) as refusal:
        invitations_ui.invitation_center(request)
    assert refusal.value.status_code == code
