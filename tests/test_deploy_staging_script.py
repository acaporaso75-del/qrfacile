"""Static guarantees for scripts/deploy_staging.sh.

The staging checkout belongs to the service user while the script runs as
root. Git rejects such repositories ("dubious ownership"), which stopped the
2026-11-21 redeploy before the swap. Every git call must therefore run as the
repository owner through as_repo_owner.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "deploy_staging.sh"


def _code_lines() -> list[str]:
    lines = []
    for raw in SCRIPT.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if line and not line.startswith("#"):
            lines.append(line)
    return lines


def test_every_git_command_runs_as_repository_owner():
    offenders = [
        line
        for line in _code_lines()
        if re.search(r"(^|[\s($])git\s", line)
        and "as_repo_owner git" not in line
        and not line.startswith("command -v git")
    ]
    assert offenders == []


def test_repository_owner_is_resolved_from_the_checkout():
    text = SCRIPT.read_text(encoding="utf-8")
    assert """repo_user="$(stat -c '%U' "$root/.git")\"""" in text
    assert 'runuser -u "$repo_user" -- "$@"' in text
    assert 'install -d -m 0700 -o "$repo_user" -g "$repo_group" "$candidate"' in text
    assert "checkout candidato non corrisponde allo SHA richiesto" in text


def test_script_is_valid_bash():
    subprocess.run(["bash", "-n", str(SCRIPT)], check=True)


def test_staging_root_accepts_an_existing_directory(tmp_path):
    shutil.copyfile(SCRIPT, tmp_path / "deploy.sh")
    (tmp_path / "staging").mkdir()
    subprocess.run(
        ["bash", "-c", 'source ./deploy.sh; [[ $(staging_root "$PWD/staging/") == "$(realpath staging)" ]]'],
        cwd=tmp_path, check=True,
    )


@pytest.mark.parametrize("target", ["relative", "/./", "./missing", "./alias", "./alias/child"])
def test_staging_root_rejects_an_invalid_target(tmp_path, target):
    shutil.copyfile(SCRIPT, tmp_path / "deploy.sh")
    (tmp_path / "staging" / "child").mkdir(parents=True)
    command = """
source ./deploy.sh
ln -s staging alias
[[ -L alias ]] || exit 2
target=$1
if [[ $target == ./* ]]; then target="$PWD/${target#./}"; fi
staging_root "$target"
"""
    env = os.environ.copy()
    if os.name == "nt":
        env["MSYS"] = "winsymlinks"
    result = subprocess.run(["bash", "-c", command, "fixture", target], cwd=tmp_path, env=env, capture_output=True)
    assert result.returncode != 0
    assert b"DEPLOY_ERROR" in result.stderr


@pytest.mark.skipif(shutil.which("shellcheck") is None, reason="shellcheck non installato")
def test_script_passes_shellcheck():
    subprocess.run(["shellcheck", str(SCRIPT)], check=True)


@pytest.mark.parametrize("failure", ["none", "first-rename", "second-rename", "copy", "health"])
def test_cutover_preserves_late_changes_and_restores_service(tmp_path, failure):
    shutil.copyfile(SCRIPT, tmp_path / "deploy.sh")
    for release in ("old", "new"):
        directory = tmp_path / release
        (directory / "uploads").mkdir(parents=True)
        (directory / "version").write_text(release)
        (directory / ".env").write_text("APP_ENV=staging\nLABEL=" + release)
        (directory / "uploads" / "removed").write_text("original")
    (tmp_path / "running").write_text("old")
    harness = r'''
source ./deploy.sh
root=old candidate=new rollback=rollback failed=failed
sha=new old_sha=old service=fixture.service
old_env_sha=$(env_digest "$root")
candidate_env_sha=$(env_digest "$candidate")
systemctl() {
  case "$1" in
    stop)
      if [[ $(cat running) == old ]]; then
        printf 'last upload' > "$root/uploads/late"
        rm -f "$root/uploads/removed"
      fi
      printf stopped > running ;;
    start) cat "$root/version" > running ;;
  esac
}
mv() {
  local from=${@: -2:1} to=${@: -1}
  if [[ $failure == first-rename && $from == "$root" && $to == "$rollback" ]] ||
     [[ $failure == second-rename && $from == "$candidate" && $to == "$root" ]]; then
    return 1
  fi
  command mv "$@"
}
cp() {
  if [[ $failure == copy ]]; then return 1; fi
  command cp "$@"
}
release_healthy() {
  [[ $(cat running) == "$1" && ! ( $failure == health && $1 == new ) ]]
}
sleep() { :; }
failure=$1
activate_candidate
'''
    result = subprocess.run(["bash", "-c", harness, "fixture", failure], cwd=tmp_path, capture_output=True)
    expected = "new" if failure == "none" else "old"
    assert (result.returncode == 0) == (failure == "none"), result.stderr
    assert (tmp_path / "old" / "version").read_text() == expected
    assert (tmp_path / "running").read_text() == expected
    assert (tmp_path / "old" / "uploads" / "late").read_text() == "last upload"
    assert not (tmp_path / "old" / "uploads" / "removed").exists()
    if failure != "none":
        assert b"ROLLBACK_OK" in result.stderr
