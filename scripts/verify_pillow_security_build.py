"""Require the official fixed Pillow revision and codecs used by label workflows."""

import json
from importlib.metadata import distribution

from PIL import features

UPSTREAM = "https://github.com/python-pillow/Pillow.git"
FIXED_REVISION = "f1d7ae17507a9131ee5f7599dd045a6ef4d40e08"


def main():
    pillow = distribution("Pillow")
    origin = json.loads(pillow.read_text("direct_url.json") or "{}")
    revision = origin.get("vcs_info", {}).get("commit_id")
    if origin.get("url") != UPSTREAM or revision != FIXED_REVISION:
        raise SystemExit("Pillow must come from the pinned upstream security revision")
    missing = [codec for codec in ("jpg", "zlib", "webp", "freetype2") if not features.check(codec)]
    if missing:
        raise SystemExit("Pillow build lacks required codecs: " + ", ".join(missing))
    print("Pillow upstream security revision and required codecs verified")


if __name__ == "__main__":
    main()
