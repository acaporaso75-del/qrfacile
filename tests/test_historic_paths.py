from unittest.mock import Mock
import pytest
from qrfacile_app.historic_paths import historic_redirect

WINE = dict(status="attiva", collision=False, slug="WINE22", qr_type="cantina")


@pytest.mark.parametrize("prefix,slug,kind,target", [
    ("e", "OLD22", "cantina", "/e/WINE22?lang=en"),
    ("r", "WINE22", "cantina", "/e/WINE22?lang=en"),
    ("r", "WINE22", "external", "/d/WINE22"),
])
def test_recorded_path(prefix, slug, kind, target):
    cur = Mock()
    cur.fetchall.return_value = [dict(WINE, qr_type=kind)]
    result = historic_redirect(cur, prefix, slug, "en")
    assert result.status_code == 302 and result.headers["location"] == target
    assert cur.execute.call_args.args[1] == (slug, f"/{prefix}/{slug}")


@pytest.mark.parametrize("rows", [[], [WINE,WINE], [dict(WINE, status="bozza")],
    [dict(WINE,collision=True)], [dict(WINE,qr_type="menu")], [dict(WINE,slug="../bad")]])
def test_never_guess(rows):
    cur = Mock()
    cur.fetchall.return_value = rows
    assert historic_redirect(cur, "e", "OLD", "it") is None


def test_no_loop_or_fuzzy_match():
    cur = Mock()
    cur.fetchall.return_value = [WINE]
    assert historic_redirect(cur, "e", "WINE22", "") is None
    assert historic_redirect(cur, "r", "OLD", "") is None
    assert historic_redirect(cur, "e", "OLD", "bad").headers["location"] == "/e/WINE22"


def test_menu_path_never_replaces_a_menu(monkeypatch):
    from fastapi.responses import Response
    from qrfacile_app.modules.menu import qr_workflow
    menu = Response("menu")
    monkeypatch.setattr(qr_workflow, "resolve_menu_qr", lambda *_: menu)
    monkeypatch.setattr(qr_workflow.resolver, "pg", Mock(side_effect=AssertionError))
    assert qr_workflow.printed_path(Mock(), "WINE22") is menu


def test_print_shop_uses_wine_path():
    from qrfacile_app.send_print import _qr_url
    request = Mock()
    request.app.state.app_base_url = "https://example.invalid"
    assert _qr_url(request, "WINE22") == "https://example.invalid/e/WINE22"
