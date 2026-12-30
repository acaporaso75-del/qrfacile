"""Module outage handling on the login screen, using a local simulated clock."""
from contextlib import contextmanager, nullcontext
from types import SimpleNamespace

import pytest

from qrfacile_app import auth_routes
from qrfacile_app.modules import switches
from tests.test_g6_sito_accesso import browser


def simulated_outage(monkeypatch, wait):
    clock = SimpleNamespace(now=100.0)
    monkeypatch.setattr(switches, "time", SimpleNamespace(monotonic=lambda: clock.now))
    monkeypatch.setattr(switches, "_cache", {})
    attempts = []

    @contextmanager
    def connect():
        attempts.append(clock.now)
        if len(attempts) == 1:
            clock.now += wait
            raise TimeoutError("simulated database delay")
        cursor = SimpleNamespace(execute=lambda *_: None, fetchone=lambda: (True,))
        yield SimpleNamespace(cursor=lambda: nullcontext(cursor))

    monkeypatch.setattr(switches, "pg", connect)
    return clock, attempts


@pytest.mark.parametrize("wait", [0, 5, 10, 30, 60])
def test_link_failure_cache_starts_at_end_of_wait(monkeypatch, wait):
    clock, attempts = simulated_outage(monkeypatch, wait)
    assert switches.is_enabled("link") is False
    failed_at = clock.now
    # Another sign-in reads Link directly, then the requested module.
    for delay in (0, switches._CACHE_SECONDS - 0.01):
        clock.now = failed_at + delay
        assert switches.is_enabled("link") is False
        assert auth_routes._module_on("menu") is False
        assert len(attempts) == 1
    clock.now = failed_at + switches._CACHE_SECONDS
    assert switches.is_enabled("link") is True
    assert len(attempts) == 2
    assert auth_routes._module_on("menu") is True
    assert len(attempts) == 3


@pytest.mark.parametrize("wait", [5, 30])
def test_sign_in_stays_available_and_recovers_after_timeout(monkeypatch, wait):
    clock, attempts = simulated_outage(monkeypatch, wait)
    client = browser()

    def page():
        response = client.get("/login", params={"next": "/app/menu"})
        assert response.status_code == 200
        return response.text

    def unavailable():
        text = page()
        assert auth_routes.LOGIN_INTRO in text
        assert 'href="/register-business"' not in text
        assert len(attempts) == 1

    unavailable()
    failed_at = clock.now
    clock.now = failed_at + switches._CACHE_SECONDS - 0.01
    unavailable()
    clock.now = failed_at + switches._CACHE_SECONDS
    text = page()
    assert auth_routes._LOGIN_INTROS["menu"] in text
    assert 'href="/register-business"' in text
    assert len(attempts) == 3
