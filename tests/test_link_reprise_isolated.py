from __future__ import annotations

import re
from concurrent.futures import ThreadPoolExecutor
from html import unescape
from threading import Barrier

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from tests.test_link_app_area import area  # noqa: F401

pytestmark = pytest.mark.integration
SITE = 'https://sito.example.test/estate'
LINK = ('/app/link/new', '/app/link/new', {'name': 'Menu del bar', 'kind': 'link'})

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
        return self.sql("SELECT count(*) AS n FROM qr_items")[0]["n"]

    def credits(self, amount):
        self.sql("INSERT INTO credit_ledger(user_id,credit_type,delta,reason,created_at) VALUES (1,'generic',%s,'t',0)", (amount,))

    def spent(self):
        return self.sql("SELECT count(*) AS n FROM credit_ledger WHERE delta<0")[0]["n"]


@pytest.fixture
def site(area):
    assert '@127.0.0.1:' in area.url and '/qrf' in area.url
    app = FastAPI()
    app.state.app_base_url = 'https://qr.example.test'
    app.include_router(area.ui.router)
    return Site(area, app)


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



def test_two_new_pages_are_distinct_operations(site):
    path, action, original = LINK
    first, second = [site.open(path, action) for _ in range(2)]
    assert first["operation"] != second["operation"]
    for fields in (first, second):
        assert site.send(action, {**fields, **original}).status_code == 303
    assert (site.created(), site.spent()) == (2, 0)


@pytest.mark.parametrize("legacy", [None, "", "non-valido"])
def test_open_page_from_before_release_remains_usable(site, legacy):
    path, action, original = LINK
    fields = {**site.open(path, action), **original}
    fields.pop("operation")
    if legacy is not None:
        fields["operation"] = legacy
    assert site.send(action, fields).status_code == 303
    assert (site.created(), site.spent()) == (1, 0)


def test_one_plan_allocation_on_concurrent_retries(site, monkeypatch):
    from qrfacile_app import module_plans

    path, action, original = LINK
    for _ in range(3):
        site.send(action, {**site.open(path, action), **original})
    calls = []

    def allocate(conn, uid, kind, resource, **options):
        calls.append((uid, kind, resource))
        return True

    monkeypatch.setattr(module_plans, "allocate", allocate)
    fields = {**site.open(path, action), **original}
    a, b = site.send_twice(action, fields)
    assert a.status_code == b.status_code == 303
    assert a.headers["location"] == b.headers["location"]
    assert re.fullmatch(r"/app/link/[0-9]+", a.headers["location"])
    assert len(calls) == 1
    assert (site.created(), site.spent()) == (4, 0)
