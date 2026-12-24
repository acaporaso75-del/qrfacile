"""Verify QRFacile's home from an exact, existing checkout on loopback only."""
from __future__ import annotations

import argparse
import json
import os
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

WIDTHS = (320, 390, 768, 1366, 2560, 3840)
NON_WINE = ("/link", "/menu", "/quiz", "/warehouse", "/events")
CARD_ACTIONS = ("/register-winery", "/link", "/menu", "/quiz", "/warehouse", "/events")

_LAYOUT = """() => {
  const chooser = document.querySelector('#scegli');
  const cards = [...chooser.querySelectorAll('.chooserCard')];
  const art = cards.map(c => c.querySelector('.chooserArt img'));
  const fits = img => {
    if (!img || !img.complete || !img.naturalWidth) return false;
    const r = img.getBoundingClientRect(), box = img.parentElement.getBoundingClientRect();
    return r.left >= box.left - 1 && r.right <= box.right + 1 &&
      r.top >= box.top - 1 && r.bottom <= box.bottom + 1;
  };
  const bottle = document.querySelector('.modularHome img[src="/static/retro-bottiglia.webp"]');
  return {
    firstSection: document.querySelector('.modularHome > section')?.className,
    overflow: Math.max(0, document.documentElement.scrollWidth - document.documentElement.clientWidth),
    columns: getComputedStyle(chooser.querySelector('.chooserGrid')).gridTemplateColumns.split(' ').length,
    moduleLinks: cards.map(c => c.querySelector('.chooserFooter a')?.getAttribute('href')),
    primaryCounts: cards.map(c => c.querySelectorAll('.chooserFooter .btn-primary').length),
    comingSoon: chooser.querySelectorAll('.chooserSoon').length,
    vignettes: art.map(img => img?.getAttribute('src')),
    artFits: art.every(fits),
    guideOnlyInWine: cards[0]?.querySelector('.chooserGuide') !== null &&
      document.querySelectorAll('.chooserGuide').length === 1,
    guideUnpublished: chooser.querySelector('.chooserGuide small')?.textContent === 'In preparazione' &&
      !chooser.querySelector('.chooserGuide a, .chooserGuide button, .chooserGuide iframe, .chooserGuide video'),
    bottleBeforePicker: !!(bottle && bottle.getBoundingClientRect().top < chooser.getBoundingClientRect().top),
    signupLinkWhileOff: !!chooser.querySelector('a[href="/register-business"]')
  };
}"""


def _git(checkout: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(checkout), *args], check=True, capture_output=True, text=True,
        env={**os.environ, "GIT_OPTIONAL_LOCKS": "0"},
    ).stdout.strip()


def _keyboard_links(page) -> dict[str, bool]:
    reached = {}
    for _ in range(32):
        page.keyboard.press("Tab")
        focused = page.evaluate("""() => {
          const el = document.activeElement;
          if (!el?.matches('#scegli .chooserFooter a')) return null;
          const style = getComputedStyle(el);
          return [el.getAttribute('href'), el.matches(':focus-visible') &&
            (style.outlineStyle !== 'none' || style.boxShadow !== 'none')];
        }""")
        if focused:
            reached[focused[0]] = focused[1]
            if all(link in reached for link in CARD_ACTIONS):
                break
    return reached


def _read_width(browser, origin: str, width: int, axe: Path) -> dict:
    context = browser.new_context(
        viewport={"width": width, "height": 850 if width < 1000 else 1080},
        is_mobile=width < 560, has_touch=width < 560, service_workers="block",
    )
    try:
        context.set_default_timeout(7000)
        context.route("**/*", lambda route: route.continue_()
                      if route.request.url.startswith(origin + "/") else route.abort())
        page = context.new_page()
        response = page.goto(origin + "/")
        if response is None or response.status != 200:
            raise RuntimeError("The home did not return HTTP 200 on loopback")
        page.locator("#scegli").wait_for()
        result = page.evaluate(_LAYOUT)
        page.add_script_tag(path=str(axe))
        critical = page.evaluate("""async () => (await axe.run({runOnly: {
          type: 'tag', values: ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa']
        }})).violations.filter(v => ['serious', 'critical'].includes(v.impact)).map(v => v.id)""")
        return {**result, "width": width, "keyboard": _keyboard_links(page), "axeSeriousCritical": critical}
    finally:
        context.close()


def _failures(result: dict) -> list[str]:
    checks = {
        "chooser_first": result["firstSection"] == "moduleChooser",
        "bottle_not_before_chooser": not result["bottleBeforePicker"],
        "reflow": result["overflow"] == 0,
        "one_action_per_module": result["moduleLinks"] == list(CARD_ACTIONS)
        and result["primaryCounts"] == [1, 0, 0, 0, 0, 0],
        "statuses": result["comingSoon"] == 5 and not result["signupLinkWhileOff"],
        "vignettes": len(set(result["vignettes"])) == 6 and result["artFits"],
        "guide_with_wine": result["guideOnlyInWine"] and result["guideUnpublished"],
        "keyboard": all(result["keyboard"].get(link) for link in CARD_ACTIONS),
        "axe": not result["axeSeriousCritical"],
    }
    return [name for name, passed in checks.items() if not passed]


def read_home(checkout: Path, sha: str, chrome: Path, axe: Path, *, gs1_preview: bool) -> dict:
    if Path(_git(checkout, "rev-parse", "--show-toplevel")).resolve() != checkout:
        raise ValueError("--checkout must be the root of an existing QRFacile worktree")
    if _git(checkout, "rev-parse", "HEAD") != sha:
        raise ValueError("--sha must match the full checkout HEAD")
    if _git(checkout, "status", "--porcelain", "--", "qrfacile_app", "static"):
        raise ValueError("The application or its static files differ from the selected commit")

    sys.dont_write_bytecode = True
    os.environ["APP_ENV"] = "test"
    os.environ.pop("DATABASE_URL", None)
    sys.path.insert(0, str(checkout))

    import uvicorn
    from fastapi import FastAPI
    from fastapi.staticfiles import StaticFiles
    from playwright.sync_api import sync_playwright

    from qrfacile_app import landing_routes

    app = FastAPI()
    app.get("/")(landing_routes.home)
    app.get("/wine")(landing_routes.wine_home)
    for path in NON_WINE:
        app.get(path)(getattr(landing_routes, f"{path[1:]}_home"))
    app.mount("/static", StaticFiles(directory=checkout / "static"), name="static")
    app.state.gs1_print = gs1_preview
    if gs1_preview:
        from qrfacile_app.retro_ui import guide_artwork

        app.get("/guide/retroetichetta/anteprima.svg")(guide_artwork)

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        origin = f"http://127.0.0.1:{sock.getsockname()[1]}"
        app.state.app_base_url = origin
        server = uvicorn.Server(uvicorn.Config(app, access_log=False, log_level="error", log_config=None))
        runner = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        runner.start()
        try:
            deadline = time.monotonic() + 8
            while not server.started and runner.is_alive() and time.monotonic() < deadline:
                time.sleep(0.03)
            if not server.started:
                raise RuntimeError("The loopback fixture did not start")
            with sync_playwright() as pw:
                browser = pw.chromium.launch(
                    executable_path=str(chrome), headless=True,
                    args=["--disable-background-networking", "--disable-sync", "--no-first-run",
                          "--disable-component-update", "--disable-gpu", "--renderer-process-limit=2"],
                )
                try:
                    reports = [_read_width(browser, origin, width, axe) for width in WIDTHS]
                    request = pw.request.new_context()
                    try:
                        photos_on = []
                        for path in ("/wine", *NON_WINE):
                            response = request.get(origin + path)
                            if response.status != 200:
                                raise RuntimeError(f"{path} returned {response.status} on loopback")
                            if "/static/qr3d.png" in response.text() or "/static/retro-bottiglia.webp" in response.text():
                                photos_on.append(path)
                    finally:
                        request.dispose()
                    for report in reports:
                        report["failures"] = _failures(report)
                    return {"sha": sha, "gs1Preview": gs1_preview, "browser": browser.version,
                            "bottleLandingPages": photos_on, "widths": reports,
                            "ok": photos_on == ["/wine"] and not any(report["failures"] for report in reports)}
                finally:
                    browser.close()
        finally:
            server.should_exit = True
            runner.join(timeout=8)
            if runner.is_alive():
                raise RuntimeError("The loopback fixture did not stop")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--checkout", type=Path, required=True)
    parser.add_argument("--sha", required=True, help="Full, expected Git HEAD of the checkout")
    parser.add_argument("--chrome", type=Path, required=True)
    parser.add_argument("--axe", type=Path, required=True, help="Local copy of axe-core; no download is performed")
    parser.add_argument("--gs1-preview", action="store_true", help="Simulate GS1 presentation in the loopback app")
    args = parser.parse_args()
    for path in (args.chrome, args.axe):
        if not path.is_file():
            parser.error(f"Required local file not found: {path}")
    report = read_home(args.checkout.resolve(), args.sha, args.chrome.resolve(), args.axe.resolve(),
                       gs1_preview=args.gs1_preview)
    print(json.dumps(report, ensure_ascii=False))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
