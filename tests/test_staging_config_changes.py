"""Offline fixture for a change to staging configuration during preparation."""
from pathlib import Path
import shutil
import subprocess

import pytest


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "deploy_staging.sh"

RUN = r'''
source ./deploy.sh
root=old candidate=new rollback=rollback failed=failed
sha=new old_sha=old service=fixture.service
fault=$1
old_env_sha=$(sha256sum < old/.env)
candidate_env_sha=$(sha256sum < new/.env)
change() {
  case "$1" in
    active) echo private-change > old/.env ;;
    candidate) echo private-change > new/.env ;;
    missing) mv old/.env old/saved ;;
  esac
}
systemctl() {
  echo "$1" >> calls
  case "$1" in
    stop)
      echo stopped > running
      if [[ "$fault" == stop-* ]]; then change "${fault#stop-}"; fi ;;
    start) cat "$root/version" > running ;;
  esac
}
release_healthy() { [[ $(cat running) == "$1" ]]; }
sleep() { :; }
if [[ "$fault" == before-* ]]; then change "${fault#before-}"; fi
activate_candidate
'''


@pytest.mark.parametrize("case", ["none", "before-active", "before-candidate", "before-missing",
                                  "stop-active", "stop-candidate", "stop-missing"])
def test_cutover_does_not_replace_changed_configuration(tmp_path, case):
    shutil.copyfile(SCRIPT, tmp_path / "deploy.sh")
    for name in ("old", "new"):
        path = tmp_path / name
        path.mkdir()
        (path / "version").write_text(name)
        (path / ".env").write_text("APP_ENV=staging\nLABEL=private-" + name + "\n")
    (tmp_path / "running").write_text("old")
    result = subprocess.run(["bash", "-c", RUN, "fixture", case], cwd=tmp_path,
                            capture_output=True, timeout=30)
    assert b"private-" not in result.stdout + result.stderr
    expected = "new" if case == "none" else "old"
    assert (result.returncode == 0) == (case == "none")
    assert (tmp_path / "running").read_text().strip() == expected
    assert (tmp_path / "old/version").read_text() == expected
    if case.startswith("before-"):
        assert not (tmp_path / "calls").exists()
    if case.startswith("stop-"):
        assert (tmp_path / "calls").read_text().splitlines() == ["stop", "start"]
        assert b"ROLLBACK_OK" in result.stderr
    if case.endswith("-active"):
        assert (tmp_path / "old/.env").read_text().strip() == "private-change"
    if case.endswith("-missing"):
        assert (tmp_path / "old/saved").exists()
