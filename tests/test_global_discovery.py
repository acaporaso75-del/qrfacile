import json
import re
from pathlib import Path

import pytest
from starlette.requests import Request

from qrfacile_app import compliance_ui, landing_routes, legal_pages, pricing_ui, seo_ui
from qrfacile_app.public_guides import GUIDES, MODULES, ORIGIN, PAGES, path
from scripts import check_public_discoverability as check, notify_indexnow

ROOT = Path(__file__).resolve().parents[1]
ROUTES = {route.path: route for route in seo_ui.router.routes}


def render(url):
    request = Request({"type": "http", "method": "GET", "path": url, "headers": [],
                       "query_string": b"", "route": ROUTES.get(url)})
    if url in seo_ui.EXAMPLES:
        return (ROOT / url[1:]).read_text(encoding="utf-8"), {}
    if url in ROUTES:
        response = ROUTES[url].endpoint(request)
    else:
        handler = {"/": landing_routes.home, "/wine": landing_routes.wine_home,
                   "/pricing": pricing_ui.pricing_page, "/ai-policy": compliance_ui.ai_policy}.get(url)
        response = (handler or getattr(legal_pages, url[1:]))(request)
    assert response.status_code == 200
    return response.body.decode(), dict(response.headers)


@pytest.mark.parametrize("url", [url for url, _ in seo_ui.PUBLIC_PAGES])
def test_public_inventory(url):
    body, headers = render(url)
    assert check.verify_public_page(url, body, headers) == []
    if url in check.CONSENT_HTML:
        assert check.verify_public_page(url, body + " ", headers)
    if url in PAGES or url in seo_ui.EXAMPLES:
        schema = json.loads(body.split('<script type="application/ld+json">')[1].split('</script>')[0])
        assert schema["url"] == ORIGIN + url
        assert body.count("<h1") == 1
        if url in PAGES:
            lang, key = PAGES[url]
            assert f'<html lang="{lang}">' in body
            assert schema["inLanguage"] == lang
            links = dict(re.findall('<link rel="alternate" hreflang="([^"]+)" href="([^"]+)"', body))
            assert links == {**{code: ORIGIN + path(code, key) for code in GUIDES},
                             "x-default": ORIGIN + path("en", key)}
            if key:
                assert schema["mainEntity"]["acceptedAnswer"]["text"] in body
                assert f'href="/static/scopri/{key}.html"' in body
            else:
                for module in MODULES:
                    assert f'href="{path(lang, module)}"' in body
    if url == "/":
        for lang in GUIDES:
            assert f'href="{path(lang)}"' in body


def test_catalogue_boundaries():
    assert len(PAGES) == 54
    assert len(set(seo_ui.PUBLIC_PAGES)) == 73
    assert all(list(d["modules"]) == list(MODULES) for d in GUIDES.values())
    assert all(path("en", key) in seo_ui.llms_txt().body.decode() for key in MODULES)
    assert all(not url.startswith((*seo_ui.PRIVATE_PATHS, "/ai-demo/", "/demo/"))
               for url, _ in seo_ui.PUBLIC_PAGES)


def test_submission_is_opt_in_and_verified(monkeypatch):
    sent = []
    monkeypatch.setattr(notify_indexnow, "urlopen", lambda *a, **k: sent.append(a))
    assert notify_indexnow.main([]) == 0
    monkeypatch.setattr(notify_indexnow, "INDEXNOW_KEY", "example-verification")
    monkeypatch.setattr(notify_indexnow, "fetch", lambda *a, **k: ("wrong", {}))
    with pytest.raises(SystemExit):
        notify_indexnow.main(["--submit"])
    assert sent == []


def test_verified_indexnow_batch(monkeypatch):
    from contextlib import nullcontext
    from types import SimpleNamespace

    sent = []
    key = "public-test-value"

    def read(origin, url, timeout):
        assert origin == ORIGIN
        if url == "/sitemap.xml":
            return seo_ui.sitemap_xml().body.decode(), {}
        return (key, {}) if url == f"/{key}.txt" else render(url)

    def send(request, timeout):
        assert request.full_url == "https://api.indexnow.org/indexnow"
        sent.append(json.loads(request.data))
        return nullcontext(SimpleNamespace(status=202))

    monkeypatch.setattr(notify_indexnow, "INDEXNOW_KEY", key)
    monkeypatch.setattr(notify_indexnow, "fetch", read)
    monkeypatch.setattr(notify_indexnow, "urlopen", send)
    assert notify_indexnow.main(["--submit"]) == 0
    assert sent == [{"host": "www.qrfacile.it", "key": key,
                     "urlList": [ORIGIN + url for url in ("/", "/pricing", *seo_ui.EXAMPLES, *PAGES)]}]
