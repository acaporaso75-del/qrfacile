"""Le connessioni dell'app restituiscono righe a dizionario: qui si usano come tali."""
from datetime import date

import pytest

from qrfacile_app import invitation_center_ui, invitation_management_ui, invitations_ui
from qrfacile_app.modules import stats


class Cursor:
    def __init__(self, rows):
        self.rows = rows

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    @property
    def connection(self):
        return self

    def cursor(self, **kwargs):
        return self

    def execute(self, sql, params=()):
        self.sql = sql

    def fetchone(self):
        return self.rows(self.sql)[0]

    def fetchall(self):
        return self.rows(self.sql)


@pytest.mark.parametrize("module", [invitation_center_ui, invitation_management_ui])
def test_winery_of_the_owner(monkeypatch, module):
    monkeypatch.setattr(module, "pg", lambda: Cursor(lambda sql: [{"id": 11}]))
    assert module._winery_id({"id": 1, "role": "winery"}) == 11


def test_invitation_uses_the_owner_winery(monkeypatch):
    class Stop(Exception):
        pass

    def create(**kwargs):
        assert kwargs["winery_id"] == 11
        raise Stop

    monkeypatch.setattr("qrfacile_app.db.pg", lambda: Cursor(lambda sql: [{"id": 11}]))
    monkeypatch.setattr(invitations_ui, "require_csrf", lambda *args: None)
    monkeypatch.setattr(invitations_ui, "require_any_role", lambda *args: {"id": 1, "role": "winery"})
    monkeypatch.setattr(invitations_ui, "create_invitation", create)
    with pytest.raises(Stop):
        invitations_ui.create(None, "s@example.invalid", "studio", "view", None, None, "x")


def test_scan_statistics_after_the_first_scan():
    today = date(2026, 12, 28)

    def rows(sql):
        for column, value in (("day", today), ("hour", 9)):
            if f"SELECT {column}," in sql:
                return [{column: value, "n": 1}]
            if f"SELECT {column} AS k" in sql:
                return [{"k": value, "n": 1}]
        return [{"k": "x", "n": 1}]

    assert stats.summary(Cursor(rows), qr_item_id=1, today=today)["total"] == 1
