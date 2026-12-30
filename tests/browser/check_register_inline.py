"""Run from the repo root. Synthetic forms, no external traffic or mail."""
import os
import runpy
import sys
from pathlib import Path
from urllib.parse import urlsplit

import pytest
from playwright.sync_api import sync_playwright

os.environ["APP_ENV"] = "test"
sys.path.insert(0, str(Path.cwd()))
ux = runpy.run_path("tests/test_ux_accesso.py")
business = runpy.run_path("tests/test_business_registration.py")
mp = pytest.MonkeyPatch()
store = {"sql": [], "commits": 0, "rollbacks": 0, "verifications": []}
business["_register_ui"](mp, store=store)
client = ux["browser"].__wrapped__(mp)
posts = []
secret = ux["PAROLA"]


def route_handler(route):
    req = route.request
    url = urlsplit(req.url)
    if url.netloc != "testserver":
        return route.abort()
    if url.path in ("/static/register-inline.js", "/static/app.css"):
        return route.fulfill(path=url.path[1:])
    if url.path == "/login":
        return route.fulfill(body="Login")
    if not url.path.startswith("/register-"):
        return route.abort()
    # Use the browser cookie jar, not the TestClient's copy.
    client.cookies.clear()
    if req.method == "POST":
        posts.append(url.path)
        res = client.post(req.url, content=req.post_data_buffer, headers=req.all_headers())
        assert secret not in res.text and secret not in str(res.headers)
    else:
        # WebKit omits Cookie on intercepted GETs. Forward only cookies
        # the browser actually holds for this test URL and path.
        headers = req.all_headers()
        cookies = req.frame.page.context.cookies([req.url])
        if cookies and "cookie" not in headers:
            headers["cookie"] = "; ".join(c["name"] + "=" + c["value"] for c in cookies)
        res = client.get(req.url, headers=headers)
    route.fulfill(status=res.status_code, body=res.content,
                  headers={k: v for k, v in res.headers.items() if k in (
                      "content-type", "content-security-policy", "set-cookie", "cache-control")})


def check_tabs(browser, width, kind, values):
    """Wait for both POSTs, then deliver the document updates in reverse order."""
    ctx = browser.new_context(viewport={"width": width, "height": 800})
    ctx.set_default_timeout(12000)
    held = []
    tabs = [ctx.new_page(), ctx.new_page()]
    emails = ["uno@example.invalid", "due@example.invalid"]
    path = "/register-" + kind
    before = len(posts)
    hold = False

    def intercept(route):
        req = route.request
        if hold and req.method == "GET" and urlsplit(req.url).path == path:
            held.append(route)
        else:
            route_handler(route)

    ctx.route("**/*", intercept)
    for tab, email in zip(tabs, emails):
        tab.goto("https://testserver" + path)
        if kind == "winery":
            tab.locator("details.register-fiscal summary").click()
        for key, value in dict(values, email=email, password=secret, password_confirm=secret).items():
            field = tab.locator(f'form input[name="{key}"]')
            if key in ux["CONSENSI"]:
                field.check()
            elif value:
                field.fill(value)
        tab.locator('[name="terms_accepted"]').evaluate("el => el.value = 'old'")
    hold = True
    for tab in tabs:
        with tab.expect_request(lambda r: r.method == "GET" and urlsplit(r.url).path == path):
            tab.locator('form button[type="submit"]').click(no_wait_after=True)
    # Route events can follow the request event.
    for _ in range(50):
        if len(held) == 2:
            break
        tabs[0].wait_for_timeout(20)
    assert len(held) == 2
    for index in (1, 0):
        tab = tabs[index]
        route_handler(held[index])
        tab.get_by_text("I documenti sono stati aggiornati", exact=False).first.wait_for()
        assert tab.locator('form input[name="email"]').input_value() == emails[index]
        assert not tab.locator('form input[name="password"]').input_value()
        assert not tab.locator("form input[type=checkbox]:checked").count()
    assert len(posts) == before + 2
    ctx.close()


with sync_playwright() as pw:
    for engine, width in [(pw.chromium, 360), (pw.webkit, 390), (pw.chromium, 1366)]:
        executable = os.getenv("QR_TEST_" + engine.name.upper())
        browser = engine.launch(executable_path=executable or None)
        page = browser.new_page(viewport={"width": width, "height": 800})
        page.set_default_timeout(4500)
        page.route("**/*", route_handler)
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        for kind, values, field in [
            ("winery", {**ux["CANTINA"], **ux["FISCALI"]}, "vat"),
            ("studio", ux["STUDIO"], "company_name"),
            ("business", business["FORM"], "business_name"),
        ]:
            page.goto("https://testserver/register-" + kind)
            if kind == "winery":
                page.locator("details.register-fiscal summary").click()
            def item(key):
                return page.locator(f'form input[name="{key}"]')
            for key, value in values.items():
                if key in ux["CONSENSI"]:
                    item(key).check()
                elif value:
                    item(key).fill(value)
            item("password").fill(secret)
            item("password_confirm").fill(secret + "x")
            button = page.locator('form button[type="submit"]')
            before = len(posts)
            button.click()
            page.wait_for_selector('#password_confirm-error')
            assert len(posts) == before
            assert item("password").input_value() == secret
            item("password_confirm").fill(secret)
            item(field).fill("01234567890" if kind == "winery" else "   ")
            if kind == "winery":
                page.locator("details.register-fiscal summary").click()
            button.click()
            page.wait_for_selector(f'#{field}-error')
            assert len(posts) == before + 1 and not errors, errors
            assert item(field).evaluate("(e)=>document.activeElement===e")
            assert item("email").input_value() == values["email"]
            assert item("password").input_value() == item("password_confirm").input_value() == secret
            assert all(item(k).is_checked() for k in ux["CONSENSI"])
            assert page.evaluate("!localStorage.length && !sessionStorage.length")
            assert secret not in page.url and page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            if kind == "business":
                item(field).fill("QA")
                button.click()
                page.wait_for_url("**/login?created=1")
            else:
                item(field).fill(values[field])
                for changed in ("terms_accepted", "privacy_acknowledged"):
                    item("password").fill(secret)
                    item("password_confirm").fill(secret)
                    for key in ux["CONSENSI"]:
                        item(key).check()
                    version = item(changed).input_value()
                    item(changed).evaluate("el => { el.value = 'old'; }")
                    sent = len(posts)
                    prior_url = page.url
                    with page.expect_response(lambda r: r.request.method == "GET" and
                                              urlsplit(r.url).path == urlsplit(prior_url).path):
                        button.click()
                    page.get_by_text("I documenti sono stati aggiornati", exact=False).first.wait_for()
                    assert page.url == prior_url
                    assert len(posts) == sent + 1 and not errors
                    assert "I documenti sono stati aggiornati" in page.locator("body").inner_text()
                    assert item("email").input_value() == values["email"]
                    assert item(field).input_value() == values[field]
                    assert item(changed).input_value() == version
                    assert not any(item(k).is_checked() for k in ux["CONSENSI"])
                    assert not item("password").input_value() and not item("password_confirm").input_value()
                    assert secret not in page.url and values["email"] not in page.url
                    assert page.evaluate("!localStorage.length && !sessionStorage.length")
                check_tabs(browser, width, kind, values)
            print(kind, width, "OK", flush=True)
        browser.close()
assert store["commits"] == 3
mp.undo()
