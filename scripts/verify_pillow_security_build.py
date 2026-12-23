"""Require the official fixed Pillow revision and codecs used by label workflows."""

import json
from importlib.metadata import distribution
from pathlib import Path
from re import fullmatch

from PIL import features

UPSTREAM = "https://github.com/python-pillow/Pillow.git"
REQUIREMENTS = Path(__file__).resolve().parents[1] / "requirements.txt"


def required_revision():
    prefix = f"Pillow @ git+{UPSTREAM}@"
    pins = [line.removeprefix(prefix) for line in REQUIREMENTS.read_text().splitlines() if line.startswith(prefix)]
    if len(pins) != 1 or not fullmatch(r"[a-f0-9]{40}", pins[0]):
        raise SystemExit("Pin Pillow to a single full upstream revision")
    return pins[0]


def main():
    pillow = distribution("Pillow")
    origin = json.loads(pillow.read_text("direct_url.json") or "{}")
    revision = origin.get("vcs_info", {}).get("commit_id")
    if origin.get("url") != UPSTREAM or revision != required_revision():
        raise SystemExit("Pillow must come from the pinned upstream security revision")
    missing = [codec for codec in ("jpg", "zlib", "webp", "freetype2") if not features.check(codec)]
    if missing:
        raise SystemExit("Pillow build lacks required codecs: " + ", ".join(missing))
    print("Pillow upstream security revision and required codecs verified")


if __name__ == "__main__":
    main()
