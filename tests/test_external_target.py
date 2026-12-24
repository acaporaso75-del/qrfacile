from unittest.mock import Mock

import pytest
from fastapi import HTTPException

from qrfacile_app.external_target import external_destination, external_redirect


@pytest.mark.parametrize(
    "target",
    [
        None,
        123,
        [],
        "",
        "/offer",
        "//example.invalid",
        "file:///tmp/x",
        "javascript:void(0)",
        "https://",
        "https://visitor@example.invalid",
        "https://@example.invalid",
        "https://example.invalid:bad",
        "https://example.invalid:65536",
        "https://example.invalid:0",
        "https://example.invalid:/path",
        "https://example.invalid/a b",
        "https://example.invalid/\n",
        "https://example.invalid/%0d",
        "https://example.invalid\\other",
        "http://localhost",
        "http://host.local",
        "http://127.0.0.1",
        "http://[::1]",
        "http://10.0.0.1",
        "http://127.1",
        "http://2130706433",
        "http://bad_name.invalid",
    ],
)
def test_bad_public_target(target):
    assert external_destination(target) is None


@pytest.mark.parametrize(
    ("target", "location"),
    [
        (
            "https://example.invalid/a%20b?x=1&y=two#section",
            "https://example.invalid/a%20b?x=1&y=two#section",
        ),
        ("http://example.invalid:8080/a", "http://example.invalid:8080/a"),
        ("https://caffè.example/novità", "https://xn--caff-8oa.example/novit%C3%A0"),
    ],
)
def test_redirect_only_to_stored_destination(target, location):
    cur = Mock()
    cur.fetchall.return_value = [
        {
            "qr_type": "external",
            "status": "attiva",
            "has_wine": False,
            "payload": {"url": target},
        }
    ]
    resp = external_redirect(cur, "LABTEST1")
    assert cur.execute.call_args.args[1] == ("LABTEST1",)
    assert resp.status_code == 302 and resp.body == b""
    assert resp.headers["location"] == location
    assert resp.headers["cache-control"] == "no-store"
    assert resp.headers["referrer-policy"] == "no-referrer"


@pytest.mark.parametrize(
    "change",
    [
        {"status": "sospesa"},
        {"status": "bozza"},
        {"status": None},
        {"qr_type": "cantina"},
        {"has_wine": True},
        {"payload": None},
        {"payload": []},
        {"payload": {}},
        {"payload": {"url": "file:///tmp/x"}},
    ],
)
def test_ineligible_targets_are_not_public(change):
    row = {
        "qr_type": "external",
        "status": "attiva",
        "has_wine": False,
        "payload": {"url": "https://example.invalid"},
    }
    cur = Mock()
    for results in ([], [row, row], [row | change]):
        cur.fetchall.return_value = results
        with pytest.raises(HTTPException) as exc:
            external_redirect(cur, "LABTEST1")
        assert exc.value.status_code == 404
