"""Lo stesso modulo inviato due volte (doppio clic, rete lenta) dà un solo risultato (PostgreSQL)."""
from __future__ import annotations

import re
import secrets
from concurrent.futures import ThreadPoolExecutor
from html import unescape
from pathlib import Path
from threading import Barrier

import psycopg
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from psycopg.rows import dict_row

from qrfacile_app import auth_core, business_card_ui, external_qr_ui, module_plans
from tests.test_link_app_area import area  # noqa: F401 - fixture condivisa

pytestmark = pytest.mark.integration
SQL = Path(__file__).resolve().parents[1] / "sql"
CARDS = "/app/business-cards"
SITE = "https://sito.example.test/estate"
PERSON = {"first_name": "Ada", "last_name": "Prova"}
# Ogni pagina che crea: dove si apre, dove invia, che cosa scrive chi la compila.
LINK = ("/app/link/new", "/app/link/new", {"name": "Menu del bar", "kind": "link"})
EXTERNAL = ("/app/new-external", "/app/new-external/create", {"target_url": SITE})
CARD = (CARDS + "/new", CARDS + "/new", {**PERSON, "intent": "draft"})
CREATORS = pytest.mark.parametrize("page", [LINK, EXTERNAL, CARD], ids=["link", "qr-link", "biglietto"])
QR_CREATORS = pytest.mark.parametrize("page", [LINK, EXTERNAL], ids=["link", "qr-link"])


class Site:
    def __init__(self, area, app):  # noqa: F811
        self.sql, self.app, self.user = area.sql, app, {"id": 1, "email": "bar@example.test", "role": "winery"}

    def client(self):
        return TestClient(self.app, follow_redirects=False, raise_server_exceptions=False)

    def open(self, path, action):
        """I campi nascosti che il browser rimanda da una pagina appena aperta."""
        with self.client() as http:
            answer = http.get(path)
        assert answer.status_code == 200
        form = re.search(rf'<form[^>]*action="{re.escape(action)}"[^>]*>(.*?)</form>', answer.text, re.S)[1]
        tags = re.findall(r'<input\b[^>]*type=["\']hidden["\'][^>]*>', form)
        return {re.search(r'name=["\']([^"\']+)', t)[1]: unescape(re.search(r'value=["\']([^"\']*)', t)[1]) for t in tags}

    def send(self, action, fields):
        with self.client() as http:
            return http.post(action, data=fields, headers={"origin": "http://testserver"})

    def send_twice(self, action, fields):
        start = Barrier(2)

        def one(_):
            start.wait(10)
            return self.send(action, fields)

        with ThreadPoolExecutor(max_workers=2) as pool:
            return list(pool.map(one, range(2)))

    def created(self):
        return (self.sql("SELECT count(*) AS n FROM qr_items")[0]["n"]
                + self.sql("SELECT count(*) AS n FROM business_cards")[0]["n"])

    def credits(self, amount):
        self.sql("INSERT INTO credit_ledger(user_id,credit_type,delta,reason,created_at) VALUES (1,'generic',%s,'t',0)", (amount,))

    def spent(self):
        return self.sql("SELECT count(*) AS n FROM credit_ledger WHERE delta<0")[0]["n"]

    def card(self):
        return self.sql("SELECT * FROM business_cards ORDER BY updated_at")[0]


@pytest.fixture
def site(area, monkeypatch):  # noqa: F811
    for name in ("pilot", "team"):
        area.sql((SQL / f"2026_business_cards_{name}.sql").read_text(encoding="utf-8"))
    area.sql("ALTER TABLE users ADD COLUMN email_verified int NOT NULL DEFAULT 1")
    for name, value in (("PILOT", "1"), ("CUSTOMERS", "1"), ("BASE_URL", "https://biglietti.example.test")):
        monkeypatch.setenv("QRFACILE_VCARD_" + name, value)
    monkeypatch.setenv("CSRF_SECRET", secrets.token_hex(24))
    app = FastAPI()
    app.state.app_base_url = "https://biglietti.example.test"
    for module in (area.ui, external_qr_ui, business_card_ui):
        app.include_router(module.router)
    state = Site(area, app)

    def db():
        return psycopg.connect(area.url, row_factory=dict_row)

    monkeypatch.setattr(external_qr_ui, "pg", db)
    monkeypatch.setattr(business_card_ui, "db", db)
    monkeypatch.setattr(external_qr_ui, "is_enabled", lambda key: False)
    for module in (area.ui, external_qr_ui, auth_core):
        monkeypatch.setattr(module, "require_any_role", lambda *a, **k: dict(state.user))
    return state


@CREATORS
@pytest.mark.parametrize("together", [True, False], ids=["insieme", "di seguito"])
def test_same_form_twice_creates_one_object(site, page, together):
    path, action, fields = page
    fields = {**site.open(path, action), **fields}
    answers = site.send_twice(action, fields) if together else [site.send(action, fields) for _ in range(2)]
    assert [a.status_code for a in answers] == [303, 303]
    assert site.created() == 1
    assert answers[0].headers["location"] == answers[1].headers["location"]


@QR_CREATORS
def test_same_form_twice_spends_one_credit(site, page):
    path, action, fields = page
    for _ in range(3):
        site.send(action, {**site.open(path, action), **fields})
    site.credits(1)
    answers = site.send_twice(action, {**site.open(path, action), **fields})
    assert site.created() == 4 and site.spent() == 1
    # Il secondo invio porta al QR creato, non all'acquisto di altri crediti.
    assert answers[0].headers["location"] == answers[1].headers["location"]
    assert "/app/billing" not in answers[0].headers["location"]


@CREATORS
def test_two_opened_pages_create_two_objects(site, page):
    path, action, fields = page
    for _ in range(2):
        assert site.send(action, {**site.open(path, action), **fields}).status_code == 303
    assert site.created() == 2


@CREATORS
@pytest.mark.parametrize("operation", [None, "", "non-valido"])
def test_pages_opened_before_the_update_still_work(site, page, operation):
    path, action, fields = page
    fields = {**site.open(path, action), **fields}
    fields.pop("operation", None)
    if operation is not None:
        fields["operation"] = operation
    for _ in range(2):
        assert site.send(action, fields).status_code == 303
    assert site.created() == 2


@pytest.mark.parametrize("page, change", [
    (LINK, {"name": "Listino"}), (LINK, {"kind": "pdf"}), (EXTERNAL, {"target_url": SITE + "/2"}), (CARD, {"first_name": "Bea"}),
    (CARD, {"intent": "publish"}),
])
def test_back_and_different_content_never_overwrites(site, page, change):
    """Tornare indietro, cambiare e inviare: nasce un secondo oggetto, il primo resta com'era."""
    path, action, fields = page
    fields = {**site.open(path, action), **fields}
    first, second = site.send(action, fields), site.send(action, {**fields, **change})
    assert (first.status_code, second.status_code) == (303, 303)
    assert first.headers["location"] != second.headers["location"]
    assert site.created() == 2


@pytest.mark.parametrize("change", [{"name": "Listino"}, {"kind": "pdf"}], ids=["titolo", "tipo"])
@pytest.mark.parametrize("together", [True, False], ids=["insieme", "di seguito"])
def test_resending_changed_link_form_charges_once(site, change, together):
    """Indietro, cambio del contenuto e doppio invio dopo i tre QR gratuiti."""
    path, action, original = LINK
    for _ in range(2):
        assert site.send(action, {**site.open(path, action), **original}).status_code == 303
    fields = {**site.open(path, action), **original}
    first = site.send(action, fields)
    assert first.status_code == 303 and site.created() == 3 and site.spent() == 0
    site.credits(2)
    changed = {**fields, **change}
    answers = site.send_twice(action, changed) if together else [site.send(action, changed) for _ in range(2)]
    assert [a.status_code for a in answers] == [303, 303]
    assert (site.created(), site.spent()) == (4, 1)
    target = answers[0].headers["location"]
    assert re.fullmatch(r"/app/link/\d+", target) and target != first.headers["location"]
    assert answers[1].headers["location"] == target
    assert site.send(action, fields).headers["location"] == first.headers["location"]
    assert (site.created(), site.spent()) == (4, 1)


@pytest.mark.parametrize("concurrent", [False, True])
def test_original_link_after_content_save_is_not_charged_again(site, concurrent):
    path, action, original = LINK
    for _ in range(3):
        assert site.send(action, {**site.open(path, action), **original}).status_code == 303
    site.credits(3)
    fields = {**site.open(path, action), **original}
    first = site.send(action, fields)
    target = first.headers["location"]
    assert re.fullmatch(r"/app/link/\d+", target)
    assert (site.created(), site.spent()) == (4, 1)
    saved = site.send(target + "/content", {"type": "link", "link_url": SITE})
    assert saved.status_code == 303 and "msg=" in saved.headers["location"]
    rows = site.sql("SELECT payload FROM qr_items WHERE id=%s", (int(target.rsplit("/", 1)[1]),))
    assert rows[0]["payload"]["url"] == SITE
    retry = site.send_twice(action, fields) if concurrent else [site.send(action, fields)]
    assert (site.created(), site.spent()) == (4, 1)
    assert all(r.status_code == 303 and r.headers["location"] == target for r in retry)
    assert site.sql("SELECT payload FROM qr_items WHERE id=%s", (int(target.rsplit("/", 1)[1]),)) == rows


@pytest.mark.parametrize("existing_variant", [False, True])
def test_retry_when_original_type_was_replaced_never_charges(site, existing_variant):
    path, action, original = LINK
    fields = {**site.open(path, action), **original, "kind": "pdf"}
    first = site.send(action, fields).headers["location"]
    variant = {**fields, "kind": "link"}
    if existing_variant:
        second = site.send(action, variant).headers["location"]
        assert second != first
    saved = site.send(first + "/content", {"type": "link", "link_url": SITE})
    assert saved.status_code == 303 and "msg=" in saved.headers["location"]
    retry = site.send(action, fields)
    assert retry.status_code == 303 and retry.headers["location"].startswith("/app/link/new?err=")
    if existing_variant:
        assert site.send(action, variant).headers["location"] == second
    assert (site.created(), site.spent()) == (1 + int(existing_variant), 0)


def test_changed_link_already_edited_is_preserved_on_retry(site):
    path, action, original = LINK
    fields = {**site.open(path, action), **original}
    assert site.send(action, fields).status_code == 303
    changed = {**fields, "name": "Listino"}
    second = site.send(action, changed)
    assert second.status_code == 303
    number = int(second.headers["location"].rsplit("/", 1)[1])
    site.sql("UPDATE qr_items SET title='Estate' WHERE id=%s", (number,))
    retry = site.send(action, changed)
    assert retry.status_code == 303 and retry.headers["location"].startswith("/app/link/new?err=")
    assert site.sql("SELECT title FROM qr_items WHERE id=%s", (number,))[0]["title"] == "Estate"
    assert (site.created(), site.spent()) == (2, 0)


@CREATORS
def test_the_form_of_one_account_never_reaches_another(site, page):
    path, action, fields = page
    fields = {**site.open(path, action), **fields}
    first = site.send(action, fields)
    site.sql("INSERT INTO legal_acceptances(user_id,document_key,document_version) VALUES (2,'terms','2026-12-link'),(2,'privacy','2026-12-link')")
    site.user["id"] = 2
    second = site.send(action, fields)
    assert (first.status_code, second.status_code) == (303, 303)
    assert first.headers["location"] != second.headers["location"]
    assert site.created() == 2


def test_new_card_published_twice_uses_one_place(site, monkeypatch):
    places = []
    monkeypatch.setattr(module_plans, "allocate", lambda conn, uid, kind, resource, **_: places.append(resource))
    answers = site.send_twice(CARD[1], {**site.open(*CARD[:2]), **PERSON, "intent": "publish"})
    assert [a.status_code for a in answers] == [303, 303]
    assert site.created() == 1 and len(set(places)) == 1
    assert site.card()["published"]["first_name"] == "Ada"


def existing(site):
    location = site.send(CARD[1], {**site.open(*CARD[:2]), **PERSON, "intent": "publish"}).headers["location"]
    return location, {**site.open(location, location), **PERSON}


@pytest.mark.parametrize("together", [True, False], ids=["insieme", "di seguito"])
@pytest.mark.parametrize("intent", ["draft", "publish", "unpublish", "resume"])
def test_saved_card_sent_twice_is_saved_once(site, intent, together):
    path, fields = existing(site)
    if intent == "resume":
        site.send(path, {**fields, "intent": "unpublish"})
        fields = {**site.open(path, path), **PERSON}
    before = site.card()["revision"]
    fields = {**fields, "first_name": "Bea", "intent": intent}
    answers = site.send_twice(path, fields) if together else [site.send(path, fields) for _ in range(2)]
    assert [(a.status_code, a.headers.get("location")) for a in answers] == [(303, path)] * 2
    card = site.card()
    assert card["revision"] == before + 1
    assert card["draft"]["first_name"] == ("Bea" if intent in ("draft", "publish") else "Ada")
    assert card["published"]["first_name"] == ("Bea" if intent == "publish" else "Ada")
    assert bool(card["suspended_at"]) is (intent == "unpublish")


@pytest.mark.parametrize("late", [
    {"first_name": "Vecchia", "intent": "draft"}, {"first_name": "Bea", "intent": "publish"},
    {"intent": "unpublish"},
])
def test_old_window_still_cannot_overwrite(site, late):
    """Solo l'invio identico viene riconosciuto: una finestra vecchia continua a ricevere l'avviso."""
    path, fields = existing(site)
    assert site.send(path, {**fields, "first_name": "Bea", "intent": "draft"}).status_code == 303
    saved = site.card()
    assert site.send(path, {**fields, **late}).status_code == 409
    assert site.card() == saved


def test_identical_form_after_other_changes_is_refused(site):
    path, fields = existing(site)
    first = {**fields, "first_name": "Bea", "intent": "draft"}
    assert site.send(path, first).status_code == 303
    assert site.send(path, {**fields, **site.open(path, path), "first_name": "Bea", "intent": "draft"}).status_code == 303
    assert site.send(path, first).status_code == 409


def test_shared_draft_sent_twice_is_saved_once(site):
    path, _ = existing(site)
    site.sql("UPDATE business_cards SET editor_user_id=2")
    site.user["id"] = 2
    fields = {**site.open(path, path), **PERSON, "first_name": "Bea", "intent": "draft"}
    assert [a.status_code for a in site.send_twice(path, fields)] == [303, 303]
    assert site.card()["draft"]["first_name"] == "Bea" and site.card()["published"]["first_name"] == "Ada"
