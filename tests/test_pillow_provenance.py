"""Only the offline unit cases substitute PEP 610 metadata and codec support."""

import json
from unittest.mock import Mock

import pytest

from scripts import verify_pillow_security_build as check


@pytest.mark.parametrize(
    "case",
    [
        "correct",
        "installed",
        "declared",
        "both",
        "origin",
        "missing",
        "vcs",
        "jpg",
        "zlib",
        "webp",
        "freetype2",
        "duplicate",
        "alternative",
    ],
)
def test_reviewed_revision(case, monkeypatch, tmp_path):
    reviewed = check.FIXED_REVISION
    different = "0" * 40
    req = tmp_path / "requirements.txt"
    pin = different if case in {"declared", "both"} else reviewed
    req.write_text(
        f"Pillow @ git+{check.UPSTREAM}@{pin}\n" * (2 if case == "duplicate" else 1)
    )
    if case == "alternative":
        with req.open("a") as out:
            out.write("pillow==1.0\n")
    monkeypatch.setattr(check, "REQUIREMENTS", req)
    meta = {
        "url": "https://example.invalid/Pillow.git"
        if case == "origin"
        else check.UPSTREAM,
        "vcs_info": {
            "vcs": "hg" if case == "vcs" else "git",
            "commit_id": different if case in {"installed", "both"} else reviewed,
        },
    }
    package = Mock()
    package.read_text.return_value = None if case == "missing" else json.dumps(meta)
    monkeypatch.setattr(check, "distribution", lambda _: package)
    monkeypatch.setattr(check, "codec_available", lambda name: name != case)
    if case == "correct":
        check.main()
        package.read_text.assert_called_once_with("direct_url.json")
    else:
        with pytest.raises(SystemExit):
            check.main()
