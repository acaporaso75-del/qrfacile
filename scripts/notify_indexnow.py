"""Dry run by default. Only report changed public URLs from this release."""
import argparse
import json
import re
from urllib.request import Request, urlopen

from qrfacile_app.seo_ui import EXAMPLES, INDEXNOW_KEY, ORIGIN, PAGES
from scripts.check_public_discoverability import fetch, verify_public_page, verify_sitemap

CHANGED = ("/", "/pricing", *EXAMPLES, *PAGES)


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--submit", action="store_true")
    args = parser.parse_args(argv)
    if not args.submit:
        print(f"Preview only: {len(CHANGED)} public URLs at {ORIGIN}")
        return 0
    if not re.fullmatch(r"[a-zA-Z0-9-]{8,128}", INDEXNOW_KEY):
        parser.error("Configure a dedicated public QRFACILE_INDEXNOW_KEY")
    key, _ = fetch(ORIGIN, f"/{INDEXNOW_KEY}.txt", timeout=10)
    if key.strip() != INDEXNOW_KEY:
        parser.error("IndexNow verification file mismatch")
    sitemap, _ = fetch(ORIGIN, "/sitemap.xml", timeout=10)
    if verify_sitemap(sitemap):
        parser.error("Production sitemap differs from this release")
    for route in CHANGED:
        page, headers = fetch(ORIGIN, route, timeout=10)
        if verify_public_page(route, page, headers):
            parser.error(f"Production metadata mismatch on {route}")
    body = {"host": "www.qrfacile.it", "key": INDEXNOW_KEY,
            "urlList": [ORIGIN + route for route in CHANGED]}
    request = Request("https://api.indexnow.org/indexnow", data=json.dumps(body).encode(),
                      headers={"Content-Type": "application/json; charset=utf-8"})
    with urlopen(request, timeout=20) as response:
        print(f"IndexNow HTTP {response.status}, count={len(CHANGED)}. Indexing unconfirmed.")
        return 0 if response.status in (200, 202) else 1


if __name__ == "__main__":
    raise SystemExit(main())
