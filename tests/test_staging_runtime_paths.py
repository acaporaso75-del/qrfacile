"""Synthetic MainPID metadata, two deployment guards, no service or database."""
import subprocess
from pathlib import Path

import pytest


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "deploy_staging.sh"

CHECK = r"""
source ./deploy.sh
root=/opt/stage
service=fixture.service
old_sha=1234567890123456789012345678901234567890
as_repo_owner() {
  case " $* " in
    *" rev-parse HEAD "*) echo "$old_sha" ;;
    *" status "*) return 0 ;;
    *) exit 98 ;;
  esac
}
systemctl() {
  [[ "$1" == show ]] || exit 97
  if [[ -f changed ]]; then echo 14; else echo 12; fi
}
readlink() { echo "$root"; }
release_healthy() {
  if [[ "$fault" == replaced && -d incoming ]]; then echo yes > changed; fi
  [[ "$1" == "$old_sha" ]]
}
fault=$2
python3() { python "$@"; }
if [[ "$1" == second ]]; then
  require_rollback_source
  echo ok > prepared
fi
mv snapshot incoming
mv change snapshot
require_rollback_source
echo permitted > permitted
"""

BASE = ["APP_ENV=staging", "APP_ROOT=/opt/stage", "STATIC_DIR=/opt/stage/static",
        "TEMPLATES_DIR=/opt/stage/templates", "UPLOADS_DIR=/opt/stage/uploads"]


def snapshot(folder, args, env):
    folder.mkdir()
    for name, entries in (("cmdline", args), ("environ", env)):
        if entries is not None:
            (folder / name).write_bytes(b"".join(x.encode() + b"\0" for x in entries))


@pytest.mark.parametrize("phase", ["first", "second"])
@pytest.mark.parametrize("case", [
    "standard", "explicit-root", "pythonpath-arg", "app-dir", "chdir", "pythonpath-env",
    "static", "templates", "app-root", "uploads", "gunicorn-env", "missing-args",
    "missing-env", "malformed-args", "empty-command", "production", "replaced",
])
def test_paths_even_when_git_cwd_and_health_agree(tmp_path, phase, case):
    script = SCRIPT.read_text(encoding="utf-8")
    assert script.count('"/proc/$1"') == 1
    script = script.replace('"/proc/$1"', '"snapshot"')
    (tmp_path / "deploy.sh").write_text(script, encoding="utf-8", newline="\n")
    snapshot(tmp_path / "snapshot", ["server"], BASE)
    args = ["server", "--name", "private-argument"]
    env = [*BASE, "UNRELATED=private-variable"]
    if case == "explicit-root":
        args += ["--chdir", "/opt/stage/", "--pythonpath=/opt/stage"]
        env.append("PYTHONPATH=/opt/stage")
    elif case == "pythonpath-arg":
        args += ["--pythonpath", "/opt/other/private-argument"]
    elif case == "app-dir":
        args += ["--app-dir=/opt/elsewhere"]
    elif case == "chdir":
        args += ["--chdir", "/opt/other"]
    elif case == "pythonpath-env":
        env.append("PYTHONPATH=/opt/other:/opt/stage")
    elif case in ("static", "templates", "app-root", "uploads", "production"):
        key = {"static": "STATIC_DIR", "templates": "TEMPLATES_DIR", "app-root": "APP_ROOT",
               "uploads": "UPLOADS_DIR", "production": "APP_ENV"}[case]
        value = "production" if key == "APP_ENV" else "/opt/stage/.private-variable"
        env = [item for item in env if not item.startswith(key + "=")] + [key + "=" + value]
    elif case == "gunicorn-env":
        env.append("GUNICORN_CMD_ARGS=--pythonpath '/opt/other'")
    elif case == "missing-args":
        args = None
    elif case == "missing-env":
        env = None
    elif case == "malformed-args":
        args.append("--pythonpath")
    elif case == "empty-command":
        args = []
    snapshot(tmp_path / "change", args, env)
    result = subprocess.run(["bash", "-c", CHECK, "fixture", phase, case], cwd=tmp_path,
                            capture_output=True, timeout=30)
    assert b"private-" not in result.stderr + result.stdout
    assert (tmp_path / "prepared").exists() == (phase == "second")
    if case in ("standard", "explicit-root"):
        assert result.returncode == 0, result.stderr
        assert (tmp_path / "permitted").exists()
    else:
        assert result.returncode == 1 and b"DEPLOY_ERROR" in result.stderr
        assert b"percorsi" in result.stderr
        assert not (tmp_path / "permitted").exists()
