"""Le pagine propongono solo azioni che la persona può completare; chi può farle continua a vederle."""
from __future__ import annotations

import re
import secrets
from contextlib import nullcontext
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from psycopg.rows import dict_row

from qrfacile_app import auth_core, auth_routes, billing_ui, db as app_db, invitations_ui, paypal_ui, start_ui, studio_area, ui_shell
from qrfacile_app.modules import switches
from tests.test_doppio_invio import CARDS, site  # noqa: F401 - fixture condivisa
from tests.test_link_app_area import area  # noqa: F401 - fixture condivisa
from tests.test_smartcard_doppio_clic import shop  # noqa: F401 - fixture condivisa

ROLES = {"winery": 1, "studio": 2, "collaborator": 3, "admin": 4}
SCHEMA = """
CREATE TEMP TABLE users(id bigint, email text, role text);
INSERT INTO users VALUES (1,'winery@example.invalid','winery'),(2,'studio@example.invalid','studio'),
  (3,'collaborator@example.invalid','collaborator'),(4,'admin@example.invalid','admin'),(9,'altra@example.invalid','winery');
CREATE TEMP TABLE wineries(id bigint, owner_user_id bigint, name text, logo_path text);
INSERT INTO wineries VALUES (100,1,'Cantina di prova',null);
CREATE TEMP TABLE qr_wines(id bigint, winery_id bigint);
CREATE TEMP TABLE wine_labels(id bigint, winery_id bigint, wine_id bigint, public_enabled boolean);
CREATE TEMP TABLE studio_clients(studio_user_id bigint, winery_id bigint, can_view boolean, can_edit boolean,
  can_create boolean, recommended_pack text);
CREATE TEMP TABLE label_collaborators(wine_label_id bigint, collaborator_user_id bigint, active boolean, can_view boolean);
CREATE TEMP TABLE invites(id bigserial, invite_type text, inviter_user_id bigint, invitee_email text,
  recipient_user_id bigint, winery_id bigint, status text, permissions_json jsonb, created_at timestamptz DEFAULT now(),
  expires_at timestamptz);
CREATE TEMP TABLE invitation_grants(invitation_id bigint, active boolean);
"""


@pytest.fixture
def pages(local_test_database_url, monkeypatch):
    import psycopg

    app = FastAPI()
    app.include_router(studio_area.router)
    app.include_router(invitations_ui.router)
    monkeypatch.setenv("CSRF_SECRET", secrets.token_hex(32))
    monkeypatch.setattr(switches, "is_enabled", lambda key: False)
    monkeypatch.setattr(ui_shell, "_credits_for_email", lambda *a: None)
    with psycopg.connect(local_test_database_url, autocommit=True, row_factory=dict_row) as conn:
        conn.execute("SET search_path TO pg_temp")
        conn.execute(SCHEMA)
        for module in (app_db, studio_area):
            monkeypatch.setattr(module, "pg", lambda: nullcontext(conn))

        def login(role):
            user = {"id": ROLES[role], "role": role, "email": f"{role}@example.invalid"}
            monkeypatch.setattr(auth_core, "get_current_user", lambda request: dict(user))

        with TestClient(app, follow_redirects=False) as client:
            yield SimpleNamespace(client=client, login=login, sql=conn.execute)


def actions(html):
    return re.findall(r"""<form[^>]*action=['"]([^'"]+)""", html)


# ---------------------------------------------------------------- area studio


@pytest.mark.integration
def test_admin_is_not_offered_an_invitation_it_cannot_send(pages):
    pages.login("admin")
    answer = pages.client.get("/studio")
    assert answer.status_code == 200 and "Cantina di prova" in answer.text
    assert "/studio/invite" not in actions(answer.text)
    assert "Invita una cantina" not in answer.text and "studio-invite-form" not in answer.text
    assert 'href="/app/invitations"' in answer.text


@pytest.mark.integration
@pytest.mark.parametrize("role", ["studio", "collaborator"])
def test_who_can_invite_still_finds_the_form(pages, role):
    pages.login(role)
    answer = pages.client.get("/studio")
    assert answer.status_code == 200
    assert "/studio/invite" in actions(answer.text)
    assert 'href="#studio-invite-form"' in answer.text and 'id="studio-invite-form"' in answer.text


# ---------------------------------------------------------------- centro inviti


def invite(pages, sender, status, *, recipient="ospite@example.invalid", days=1):
    return pages.sql(
        """INSERT INTO invites(invite_type,inviter_user_id,invitee_email,winery_id,status,permissions_json,expires_at)
           VALUES ('studio',%s,%s,100,%s,'{}',now()+%s*interval '1 day') RETURNING id""",
        (ROLES.get(sender, 9), recipient, status, days)).fetchone()["id"]


@pytest.mark.integration
@pytest.mark.parametrize("role", ["winery", "studio", "admin"])
def test_sent_invitations_show_only_allowed_actions(pages, role):
    pending, expired, accepted = (invite(pages, role, "pending"), invite(pages, role, "pending", days=-1),
                                  invite(pages, role, "accepted"))
    pages.sql("INSERT INTO invitation_grants VALUES (%s,true)", (accepted,))
    pages.login(role)
    answer = pages.client.get("/app/invitations")
    assert answer.status_code == 200 and answer.text.count("<article") == 3
    expected = {f"/app/invitations/{pending}/resend", f"/app/invitations/{pending}/revoke",
                f"/app/invitations/{expired}/resend", f"/app/invitations/{accepted}/access/revoke"}
    shown = {a for a in actions(answer.text) if re.match(r"/app/invitations/\d", a)}
    assert shown == (set() if role == "admin" else expected)


@pytest.mark.integration
@pytest.mark.parametrize("role", ["winery", "studio", "admin"])
def test_a_received_invitation_can_still_be_opened(pages, role):
    number = invite(pages, "altra", "pending", recipient=f"{role}@example.invalid")
    pages.login(role)
    pages.client.cookies.set(invitations_ui.RESUME_COOKIE, invitations_ui._resume_value(number))
    assert "href='/app/invite/resume'>Apri</a>" in pages.client.get("/app/invitations").text


# ---------------------------------------------------------------- centro moduli

SPENTO = "QRFacile Link non è attivo in questo momento"


@pytest.fixture
def start(monkeypatch):
    app = FastAPI()
    app.include_router(start_ui.router)
    monkeypatch.setattr(start_ui, "pg", lambda: (_ for _ in ()).throw(RuntimeError("nessun database")))
    monkeypatch.setattr(start_ui, "require_csrf_or_same_origin", lambda request: None)
    monkeypatch.setattr(start_ui, "remember_module", lambda *a: None)
    monkeypatch.setattr(ui_shell, "_credits_for_email", lambda *a: None)

    def client(role, *, link, accepted=True):
        user = {"id": 1, "email": "prova@example.invalid", "role": role}
        monkeypatch.setattr(start_ui, "require_any_role", lambda *a, **k: dict(user))
        monkeypatch.setattr(start_ui, "modules_for", lambda u: {"wine": role != "business", "link": accepted})
        monkeypatch.setattr(switches, "is_enabled", lambda key: link and key == "link")
        return TestClient(app, follow_redirects=False)

    return client


@pytest.mark.parametrize("accepted", [True, False])
def test_business_sees_that_link_is_off_and_where_to_ask(start, accepted):
    html = start("business", link=False, accepted=accepted).get("/app/start").text
    assert SPENTO in html
    assert 'value="qr_link"' not in html and 'value="link"' not in html
    assert '<a href="/support"' in html and 'id="link-spento"' in html
    assert 'value="wine_activate"' in html


@pytest.mark.parametrize("mode", ["qr_link", "link"])
def test_old_page_of_a_business_gets_the_reason(start, mode):
    answer = start("business", link=False).post("/app/start/select", data={"mode": mode})
    target = urlsplit(answer.headers["location"])
    assert (answer.status_code, target.path) == (303, "/app/start")
    assert SPENTO in parse_qs(target.query)["err"][0]


@pytest.mark.parametrize("role", ["winery", "studio", "admin"])
def test_other_roles_keep_the_simple_qr_link(start, role):
    client = start(role, link=False)
    html = client.get("/app/start").text
    assert 'value="qr_link"' in html and SPENTO not in html
    assert client.post("/app/start/select", data={"mode": "qr_link"}).headers["location"] == "/app/new-external"


@pytest.mark.parametrize("role,link,target,saved", [
    ("winery", False, "/app/new-external", []), ("studio", False, "/app/new-external", []),
    ("admin", False, "/app/link", ["link"]), ("business", True, "/app/link", ["link"]), ("winery", True, "/app/link", ["link"]),
])
def test_old_page_never_leads_to_a_module_that_is_off(start, monkeypatch, role, link, target, saved):
    client, remembered = start(role, link=link), []
    monkeypatch.setattr(start_ui, "remember_module", lambda user_id, key: remembered.append(key))
    assert client.post("/app/start/select", data={"mode": "link"}).headers["location"] == target
    assert remembered == saved


@pytest.mark.parametrize("role", ["business", "winery", "studio", "admin"])
def test_link_switched_on_is_offered_to_everyone(start, role):
    client = start(role, link=True)
    html = client.get("/app/start").text
    assert 'value="link"' in html and SPENTO not in html
    assert client.post("/app/start/select", data={"mode": "link"}).headers["location"] == "/app/link"


# ---------------------------------------------------------------- menu, crediti e accesso con Link spento


def hrefs(html):
    return re.findall(r'href="(/[^"]*)"', html)


@pytest.mark.parametrize("link", [True, False])
@pytest.mark.parametrize("role", ["business", "winery", "studio", "admin"])
def test_menu_opens_link_only_when_it_is_on(monkeypatch, role, link):
    monkeypatch.setattr(switches, "is_enabled", lambda key: link)
    html = ui_shell.page(title="T", subtitle="S", body_html="", user_email="a@b", role=role, credits={"generic": 1})
    assert ("/app/link" in hrefs(html)) is link
    home = "/app/link" if role == "business" and link else "/app/start"
    assert f'<a class="btn" href="{home}">Menu</a>' in html
    assert ("I miei QR" in html) is (role == "business" and link)


def credits_page(monkeypatch, role, *, link):
    connection = SimpleNamespace(cursor=lambda **k: nullcontext(None), commit=lambda: None)
    monkeypatch.setattr(billing_ui, "pg", lambda: nullcontext(connection))
    monkeypatch.setattr(billing_ui, "require_any_role", lambda *a, **k: {"id": 9, "email": "b@x", "role": role})
    for name, value in {"_cleanup_old_pending_orders": None, "_ledger": [], "_orders": [], "_active_subscription": None,
                        "_recommended_pack_from_invite": None, "_annual_allowances": "", "_balances": {"generic": 1}}.items():
        monkeypatch.setattr(billing_ui, name, lambda *a, _v=value, **k: _v)
    # Vendite Link accese e, con Link acceso, controllo del pagamento superato: i rifiuti sono in test_g5_link_spento.
    monkeypatch.setattr(switches, "is_enabled", lambda key: key == "link_sales_it" or (link and key == "link"))
    if link:
        monkeypatch.setattr(paypal_ui, "_live_checkout_gate", lambda *a: None)
    app = FastAPI()
    app.include_router(billing_ui.router)
    return TestClient(app, cookies={auth_core.COOKIE: "prova"}).get("/app/billing").text


@pytest.mark.parametrize("link,target", [(True, "/app/link"), (False, "/app/start#link-spento")])
def test_business_credits_page_opens_a_valid_page(monkeypatch, link, target):
    html = credits_page(monkeypatch, "business", link=link)
    assert re.findall(r"""href=['"]([^'"]+)['"][^>]*>I miei QR</a>""", html) == [target]


def link_pack(html):
    card, = [c for c in re.findall(r'(?s)<article class="billingPack.*?</article>', html) if "QR Link 10" in c]
    return card


@pytest.mark.parametrize("role", ["business", "winery", "studio", "admin"])
def test_live_link_pack_is_not_sold_while_link_is_off(monkeypatch, role):
    """Vendita reale solo simulata: si compone la pagina, senza ordini ne' chiamate."""
    monkeypatch.setenv("PAYPAL_MODE", "live")
    card = link_pack(credits_page(monkeypatch, role, link=False))
    assert SPENTO in card and "29" in card
    for refused in ("/app/link", "<form", "<button", "/paypal/start", "obbligo di pagare"):
        assert refused not in card, refused


@pytest.mark.parametrize("mode,link", [("live", True), ("sandbox", True), ("sandbox", False)])
@pytest.mark.parametrize("role", ["business", "winery"])
def test_link_pack_stays_on_sale_otherwise(monkeypatch, role, mode, link):
    monkeypatch.setenv("PAYPAL_MODE", mode)
    card = link_pack(credits_page(monkeypatch, role, link=link))
    assert 'action="/paypal/start"' in card and "<button" in card and SPENTO not in card
    assert ('<a href="/app/link">apri Link e verifica le condizioni del modulo</a>' in card) is (mode == "live")
    assert ("Ordine con obbligo di pagare" in card) is (mode == "live")


@pytest.mark.parametrize("role,path,link,expected", [
    ("business", "/app/link", False, "/app/start"), ("business", "/app/link", True, "/app/link"),
    ("business", "/app/dashboard", False, "/app/dashboard"), ("winery", "/app/link", False, "/app/dashboard"),
    ("studio", "/app/link", False, "/app/start"), ("collaborator", "/app/link", False, "/app/start"),
    ("winery", "/app/link", True, "/app/link"), ("studio", "/app/link", True, "/app/link"),
    ("admin", "/app/link", False, "/app/link"), ("studio", "/app/start", False, "/app/start"),
])
def test_first_page_after_login_exists(monkeypatch, role, path, link, expected):
    monkeypatch.setattr(switches, "is_enabled", lambda key: link)
    assert auth_routes.reachable_landing(role, path) == expected


# ---------------------------------------------------------------- acquisto SmartCard (PayPal finto)


@pytest.mark.integration
def test_refused_quote_returns_to_the_smartcard_page(site, shop):  # noqa: F811
    fields = shop.form()
    site.sql("UPDATE billing_profiles SET country='DE', vat_number='DEPROVA1' WHERE user_id=1")
    answer = site.send("/paypal/start", fields)
    target = urlsplit(answer.headers["location"])
    assert (answer.status_code, target.path) == (303, CARDS)
    assert "Gli acquisti dall'estero non sono ancora attivi" in parse_qs(target.query)["err"][0]
    assert shop.orders() == [] and shop.sent == []
