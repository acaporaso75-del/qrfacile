"""«Aggiorna elenco QR» apre ogni volta un indirizzo nuovo: con lo stesso il browser scorre e non ricarica."""
import re
from html import unescape
from urllib.parse import parse_qsl, urlsplit

import pytest
from fastapi import Request

from qrfacile_app import ai_bindings


def refresh_link(monkeypatch, query):
    monkeypatch.setattr(ai_bindings, "production", lambda: False)
    request = Request({"type": "http", "method": "GET", "scheme": "http", "path": "/app/ai/vcard/prova",
                       "server": ("testserver", 80), "query_string": query.encode(), "headers": []})
    _, guide = ai_bindings.steps(request, None, "vcard", 1)
    raw = re.search(r'href="([^"]*)">Aggiorna elenco QR</a>', guide)[1]
    assert "<" not in raw and "'" not in raw
    return urlsplit(unescape(raw))


@pytest.mark.parametrize("query", ["", "da=menu", "da=menu&da=due&nota=a%26b%22%3Cb%3E%27"])
def test_every_page_offers_a_new_address_with_its_parameters(monkeypatch, query):
    first = refresh_link(monkeypatch, query)
    second = refresh_link(monkeypatch, first.query)
    assert first.query and len({query, first.query, second.query}) == 3
    for link in (first, second):
        assert (link.path, link.fragment) == ("/app/ai/vcard/prova", "grafica")
        kept = parse_qsl(link.query)
        assert kept[:-1] == parse_qsl(query)
