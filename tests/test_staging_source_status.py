"""Exercise both staging rollback checks without accessing a service or a database."""
from __future__ import annotations

import subprocess
from pathlib import Path

import pytest


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "deploy_staging.sh"

GUARD = r"""
source ./deploy.sh
root="$PWD"
old_sha=1234567890123456789012345678901234567890
sha=abcdef1234567890123456789012345678901234
service=fixture.service
runtime_paths_match() { return 0; }
fault=$1
phase=$2
as_repo_owner() {
  case " $* " in
    *" rev-parse HEAD "*) echo "$old_sha" ;;
    *" cat-file "*) return 0 ;;
    *" status "*)
      echo checked >> status-checks
      [[ "$step" == "$phase" ]] || return 0
      case "$fault" in
        clean) return 0 ;;
        denied) echo 'fatal: index not readable' >&2; return 128 ;;
        silent) return 128 ;;
        warning) echo 'warning: incomplete listing' >&2 ;;
        untracked) echo '?? temporary' ;;
        modified) echo ' M tracked' ;;
        *) exit 99 ;;
      esac ;;
    *) exit 98 ;;
  esac
}
systemctl() { [[ "$1" == show ]] || exit 97; echo 12; }
readlink() { echo "$root"; }
release_healthy() { [[ "$1" == "$old_sha" ]]; }
step=first
# BEGIN_PREFLIGHT
echo prepared > prepared
step=second
require_rollback_source
echo permitted > permitted
"""


@pytest.mark.parametrize("phase", ["first", "second"])
@pytest.mark.parametrize("fault", ["clean", "denied", "silent", "warning", "untracked", "modified"])
def test_rollback_requires_a_readable_clean_checkout(tmp_path, phase, fault):
    script = SCRIPT.read_text(encoding="utf-8")
    (tmp_path / "deploy.sh").write_text(script, encoding="utf-8", newline="\n")
    # Include the initial check even on versions where status ran only once.
    before = script[script.index('old_sha="$(as_repo_owner'):script.index("\ntimestamp=")]
    assert before.strip().endswith("require_rollback_source")
    command = GUARD.replace("# BEGIN_PREFLIGHT", before)
    result = subprocess.run(
        ["bash", "-c", command, "fixture", fault, phase],
        cwd=tmp_path, capture_output=True, timeout=15,
    )
    if fault == "clean":
        assert result.returncode == 0, result.stderr
        assert (tmp_path / "permitted").exists()
        assert (tmp_path / "status-checks").read_text().splitlines() == ["checked", "checked"]
    else:
        assert result.returncode != 0
        assert b"DEPLOY_ERROR" in result.stderr
        assert (tmp_path / "prepared").exists() == (phase == "second")
        assert not (tmp_path / "permitted").exists()


@pytest.mark.parametrize("change", ["none", "tracked", "untracked", "broken-index"])
def test_real_git_after_preparation(tmp_path, change):
    """Use a throwaway Git repo. The simulated service must never be stopped."""
    (tmp_path / "deploy.sh").write_bytes(SCRIPT.read_bytes())
    command = r"""
source ./deploy.sh
root="$PWD/app"
service=fixture.service
runtime_paths_match() { return 0; }
as_repo_owner() { "$@"; }
systemctl() { [[ "$1" == show ]] || exit 97; echo 12; }
readlink() { echo "$root"; }
release_healthy() { [[ "$1" == "$old_sha" ]]; }
unset GIT_DIR GIT_WORK_TREE GIT_INDEX_FILE GIT_COMMON_DIR GIT_OBJECT_DIRECTORY
unset MSYS2_ARG_CONV_EXCL
export GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_NOSYSTEM=1
git init -q app
echo original > app/file
git -C app add file
git -C app -c user.name=Fixture -c user.email=fixture@example.invalid -c commit.gpgsign=false commit -qm initial
old_sha="$(git -C app rev-parse HEAD)"
require_rollback_source
echo checked > first
case "$1" in
  tracked) echo changed >> app/file ;;
  untracked) echo new > app/untracked ;;
  broken-index)
    echo invalid > synthetic-index
    export GIT_INDEX_FILE=../synthetic-index
    git -C app status --short > status-output 2>/dev/null && exit 97
    [[ ! -s status-output ]] || exit 98 ;;
esac
require_rollback_source
echo allowed > second
"""
    result = subprocess.run(
        ["bash", "-c", command, "fixture", change],
        cwd=tmp_path, capture_output=True, timeout=40,
    )
    assert (tmp_path / "first").is_file(), result.stderr
    assert (tmp_path / "second").is_file() == (change == "none")
    if change == "none":
        assert result.returncode == 0
    else:
        assert result.returncode != 0 and b"DEPLOY_ERROR" in result.stderr
        if change == "broken-index":
            assert b"non verificabile" in result.stderr
