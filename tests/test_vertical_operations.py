from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import re
import secrets

import psycopg
import pytest
from fastapi import FastAPI, HTTPException
from psycopg.rows import dict_row

from qrfacile_app import auth_core, csrf_core
from qrfacile_app.modules import private_editor, public
from qrfacile_app.modules.events import attendance
from qrfacile_app.modules.warehouse import stock
from tests.module_http import request, form_csrf
from tests.test_event_program_content import _form
from tests.test_link_app_area import area  # noqa: F401
from tests.test_restaurant_menu_content import _form as menu_form
from qrfacile_app.modules.menu.app_ui import MENU
from qrfacile_app.modules.warehouse.app_ui import DRAFTS as ITEMS

ROOT = Path(__file__).resolve().parents[1]
pytestmark = pytest.mark.integration


@pytest.fixture
def lab(area, monkeypatch):
    def db():
        return psycopg.connect(area.url, row_factory=dict_row)

    for mod in (stock, attendance, private_editor, public):
        monkeypatch.setattr(mod, "pg", db)
    monkeypatch.setattr(auth_core, "_session_user_id", {"owner-fixture": 1, "other": 2}.get)
    monkeypatch.setattr(auth_core, "_load_user", lambda uid: {"id": uid, "role": "business"})
    monkeypatch.setattr(csrf_core, "_secret", lambda: b"csrf-test-fixture")
    with db() as c:
        for name in ("vertical_editors", "vertical_operations"):
            for _ in range(2):
                c.execute((ROOT / "sql" / f"2026_{name}.sql").read_text())
        assert not c.execute("SELECT bool_or(enabled) AS on_ FROM module_switches").fetchone()["on_"]
    app = FastAPI()
    app.include_router(stock.router)
    app.include_router(attendance.router)
    return app, db


def race(fn):
    def worker(i):
        try:
            fn(i)
            return 200
        except HTTPException as exc:
            return exc.status_code
    with ThreadPoolExecutor(max_workers=2) as pool:
        return sorted(pool.map(worker, (1, 2)))


def test_stock_is_private_and_never_negative(lab):
    app, db = lab
    with db() as c:
        cur = c.cursor()
        item = ITEMS.create(cur, 1, dict(title="Casse", code="0005", note="", location="Zona 1"))
        assert ITEMS.mark_published(cur, 1, item)
    path = f"/app/warehouse/{item}/stock"
    assert request(app, path, actor="other").status == 404
    assert request(app, path, actor=None).status == 303
    form = dict(qty="8", direction="in", note="Iniziale", operation=secrets.token_hex(16))
    assert request(app, path, fields=form).status == 403
    form.update(form_csrf(request(app, path), path))
    for _ in range(2):
        assert request(app, path, fields=form).status == 303
    assert request(app, path, fields={**form, "qty": "9"}).status == 409
    assert race(lambda _: stock.record_movement(1, item, {**form, "direction": "out", "qty": "7",
                                                          "operation": secrets.token_hex(16)})) == [200, 409]
    with db() as c:
        assert stock.balance(c.cursor(), item) == 1
        assert c.execute("SELECT count(*) AS n FROM credit_ledger").fetchone()["n"] == 0


def test_single_use_invitations_and_optional_vote(lab):
    app, db = lab
    with db() as c:
        cur = c.cursor()
        data = attendance.PROGRAM.parse(dict(_form(), allow_invites="yes"), {}, None, qr_item_id=0)
        item = attendance.DRAFTS.create(cur, 1, data)
        assert attendance.DRAFTS.mark_published(cur, 1, item)
        slug = attendance.DRAFTS.get_published(cur, 1, item)["slug"]
    path = f"/app/events/{item}/invites"
    assert request(app, path, actor="other").status == 404
    assert request(app, path, fields={"count": "1"}).status == 403
    fields = dict(form_csrf(request(app, path), path), count="2")
    response = request(app, path, fields=fields)
    assert response.status == 200 and b"no-store" in response.headers[b"cache-control"]
    code, second = re.findall("<code>([^<]+)</code>", response.body.decode())
    assert code not in request(app, path).body.decode()
    html = attendance.PROGRAM.public_response(data, slug=slug).body.decode()
    vote = re.search(r'<option value="([a-f0-9]{64})"', html)[1]
    assert race(lambda _: attendance.confirm(slug, code, vote)) == [200, 409]
    confirm = f"/a/{slug}/confirm"
    assert request(app, confirm, fields={"invite": second, "preference": "stale"}, actor=None).status == 409
    assert request(app, confirm, fields={"invite": second}, actor=None).status == 200
    with db() as c:
        rows = c.execute("SELECT digest,preference FROM event_passes WHERE confirmed_at IS NOT NULL").fetchall()
        assert len(rows) == 2 and sum(bool(r["preference"]) for r in rows) == 1
        assert all(r["digest"] not in (code, second) for r in rows)


def test_full_menu(lab):
    payload = dict(menu_form(), menu_s6_title="Digestivi", menu_s6_d12_name="Amaro",
                   menu_s6_d12_price="4", menu_s6_d12_allergens_en="Almonds")
    data = MENU.parse(payload, {}, None, qr_item_id=0)
    assert data["sections"][-1]["dishes"][0]["price"] == "4,00"
    assert "Almonds" in MENU.public_response(data, slug="MENU").body.decode()
