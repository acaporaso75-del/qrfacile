"""Exercise the actual staging backup preflight without a database or service."""
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

import pytest


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "deploy_staging.sh"
KEY = "QRFACILE_RELEASE_SHA"
OLD, NEW = "a" * 40, "b" * 40


def embedded(prefix):
    text = SCRIPT.read_text(encoding="utf-8")
    line, = [line for line in text.splitlines() if line.startswith(prefix)]
    return line, text.split(line + "\n", 1)[1].split("\nPY\n", 1)[0]


def run(text, args):
    with patch.object(sys, "argv", ["-", *map(str, args)]):
        exec(compile(text, "<staging-fixture>", "exec"), {})


@pytest.mark.parametrize("release", [
    NEW, "private-invalid", f"{OLD}\n{KEY}={OLD}", f"{NEW}\n{KEY}={OLD}",
    f"{OLD}\nexport {KEY}={NEW}", f"{OLD}\n{KEY}", f"{OLD}\n{KEY} = {NEW}",
])
def test_preexisting_version_conflict_stops_before_dump(tmp_path, release):
    _, code = embedded('"$root/venv/bin/python" - "$root/.env"')
    path = tmp_path / ".env"
    original = f"APP_ENV=staging\nDATABASE_URL=postgresql://test@localhost/test\n{KEY}={release}\n"
    path.write_text(original, encoding="utf-8")
    with patch.object(subprocess, "run") as dump:
        with pytest.raises(SystemExit) as exc:
            run(code, [path, "fixture.dump", OLD])
        dump.assert_not_called()
    assert KEY in str(exc.value) and "private-" not in str(exc.value)
    assert path.read_text(encoding="utf-8") == original


@pytest.mark.parametrize("entry", [
    "", f"# {KEY}={NEW}", f"{KEY}={OLD}", f" {KEY} = '{OLD}'",
    f'{KEY}="{OLD.upper()}"', f"{KEY}=", f"OTHER_{KEY}={NEW}",
])
def test_checkout_or_matching_release_and_single_candidate_declaration(tmp_path, entry):
    line, code = embedded('"$root/venv/bin/python" - "$root/.env"')
    assert '"$dump_file" "$old_sha"' in line
    path = tmp_path / ".env"
    original = f"APP_ENV=staging\nDATABASE_URL=postgresql://test@localhost/test\n{entry}\n"
    path.write_text(original, encoding="utf-8")
    with patch.object(subprocess, "run") as dump:
        run(code, [path, "fixture.dump", OLD])
        dump.assert_called_once()
        assert dump.call_args.args[0][0] == "pg_dump"
    assert path.read_text(encoding="utf-8") == original
    _, prepare = embedded('"$candidate/venv/bin/python" - "$candidate/.env"')
    run(prepare, [path, NEW])
    lines = path.read_text(encoding="utf-8").splitlines()
    assert [s for s in lines if s.partition("=")[0].strip() == KEY] == [f"{KEY}={NEW}"]
    if entry.startswith(("#", "OTHER_")):
        assert entry in lines
