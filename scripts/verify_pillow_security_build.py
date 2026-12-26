"""Require the official fixed Pillow revision and codecs used by label workflows."""

import json
import re
from importlib.metadata import distribution
from pathlib import Path

UPSTREAM = "https://github.com/python-pillow/Pillow.git"
# GHSA-rr9w-vmjp-9cg9: review the upstream fix before changing this revision.
FIX_URL = "https://github.com/python-pillow/Pillow/commit/f1d7ae17507a9131ee5f7599dd045a6ef4d40e08"
FIXED_REVISION = FIX_URL.rsplit("/", 1)[1]
REQUIREMENTS = Path(__file__).resolve().parents[1] / "requirements.txt"


def verify_requirement():
    prefix = f"Pillow @ git+{UPSTREAM}@"
    lines = REQUIREMENTS.read_text(encoding="utf-8").splitlines()
    pins = [
        line.strip()
        for line in lines
        if re.match(r"(?i)^pillow(?:$|[\s@=<>!~;\[])", line.strip())
    ]
    if pins != [prefix + FIXED_REVISION]:
        raise SystemExit(
            "requirements.txt must pin the reviewed Pillow security revision"
        )


def verify_provenance():
    verify_requirement()
    pillow = distribution("Pillow")
    origin = json.loads(pillow.read_text("direct_url.json") or "{}")
    vcs_info = origin.get("vcs_info", {})
    if (
        origin.get("url") != UPSTREAM
        or vcs_info.get("vcs") != "git"
        or vcs_info.get("commit_id") != FIXED_REVISION
    ):
        raise SystemExit("Pillow must come from the pinned upstream security revision")
    print("Pillow Git provenance verified:", FIXED_REVISION)


def codec_available(name):
    from PIL import features

    return features.check(name)


def main():
    verify_provenance()
    missing = [
        codec
        for codec in ("jpg", "zlib", "webp", "freetype2")
        if not codec_available(codec)
    ]
    if missing:
        raise SystemExit("Pillow build lacks required codecs: " + ", ".join(missing))
    print("Pillow upstream security revision and required codecs verified")


if __name__ == "__main__":
    main()
