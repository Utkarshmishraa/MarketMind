"""T-1200: the one-time host folder rename athena-state -> server-state and athena-candles -> server-candles (T-1202
deletes it after the first deploy). It renames only while the stack's containers are stopped, never merges, copies or
deletes, and stops with a clear error when both the old and the new folder exist.

run-docker.sh (Linux) runs for real against a temporary data root, with `id`, `install` and `docker` replaced by stubs
on PATH; Run-Docker.ps1 (Windows) is checked for the same rule and order.
"""
from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
RUNNER = ROOT / "deploy" / "docker" / "run-docker.sh"
PS_RUNNER = ROOT / "deploy" / "docker" / "Run-Docker.ps1"
OLD_STATE, OLD_CANDLES = "athena-state", "athena-candles"  # T-1202: the old names this migration renames

STUBS = {
    "id": "#!/bin/sh\necho 0\n",
    # install -d [-o U -g G] -m MODE DIR: create the directory only (no chown in a test)
    "install": '#!/bin/sh\nfor last in "$@"; do :; done\nmkdir -p "$last"\n',
    "docker": '#!/bin/sh\necho "docker $*" >> "$DOCKER_LOG"\n[ "$1" = ps ] && echo c0ffee\nexit 0\n',
}


def run(tmp_path: Path, action: str) -> subprocess.CompletedProcess:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    for name, body in STUBS.items():
        (bin_dir / name).write_text(body, encoding="utf-8")
        (bin_dir / name).chmod(0o755)
    env = dict(os.environ, PATH=f"{bin_dir}{os.pathsep}{os.environ['PATH']}", DOCKER_LOG=str(tmp_path / "docker.log"),
               MARKETMIND_DATA_ROOT=str(tmp_path / "data"), MARKETMIND_HOME=str(tmp_path / "home"))
    return subprocess.run([shutil.which("bash") or "bash", str(RUNNER), action], env=env, capture_output=True,
                          text=True, timeout=60)


def docker_calls(tmp_path: Path) -> list[str]:
    log = tmp_path / "docker.log"
    return log.read_text(encoding="utf-8").splitlines() if log.exists() else []


def test_prepare_stops_the_stack_then_renames_the_old_folders_with_their_contents(tmp_path):
    data = tmp_path / "data"
    (data / OLD_STATE).mkdir(parents=True)
    (data / OLD_STATE / "news.db").write_text("kept", encoding="utf-8")
    (data / OLD_CANDLES / "zerodha").mkdir(parents=True)
    result = run(tmp_path, "prepare")
    assert result.returncode == 0, result.stderr
    assert (data / "server-state" / "news.db").read_text(encoding="utf-8") == "kept"
    assert (data / "server-candles" / "zerodha").is_dir()
    assert not (data / OLD_STATE).exists() and not (data / OLD_CANDLES).exists()
    calls = docker_calls(tmp_path)
    assert calls[0].startswith("docker ps -q --filter label=com.docker.compose.project=marketmind-prod")
    assert calls[1] == "docker stop c0ffee"


def test_prepare_refuses_when_both_names_exist_and_changes_nothing(tmp_path):
    data = tmp_path / "data"
    for name in (OLD_STATE, "server-state"):
        (data / name).mkdir(parents=True)
        (data / name / "marker").write_text(name, encoding="utf-8")
    result = run(tmp_path, "prepare")
    assert result.returncode != 0
    assert "both" in result.stderr and "Nothing was changed" in result.stderr
    assert (data / OLD_STATE / "marker").read_text(encoding="utf-8") == OLD_STATE
    assert (data / "server-state" / "marker").read_text(encoding="utf-8") == "server-state"
    assert docker_calls(tmp_path) == []   # nothing was stopped


def test_prepare_without_old_folders_touches_no_container(tmp_path):
    result = run(tmp_path, "prepare")
    assert result.returncode == 0, result.stderr
    assert (tmp_path / "data" / "server-state").is_dir() and (tmp_path / "data" / "server-candles").is_dir()
    assert docker_calls(tmp_path) == []
    assert run(tmp_path, "prepare").returncode == 0   # idempotent


def test_up_refuses_until_prepare_has_renamed_the_folders(tmp_path):
    (tmp_path / "data" / OLD_CANDLES).mkdir(parents=True)
    result = run(tmp_path, "up")
    assert result.returncode != 0 and "sudo" in result.stderr and "prepare" in result.stderr
    assert (tmp_path / "data" / OLD_CANDLES).is_dir() and docker_calls(tmp_path) == []


@pytest.mark.parametrize("needle", [
    "throw \"T-1200: both $oldDir and $newDir exist. Nothing was changed",
    "if ($Service.Count -gt 0) { throw \"T-1200: the server's data folders still have their old names",
    "& docker stop @running",
    "Move-Item -LiteralPath $pair[0] -Destination $pair[1] -ErrorAction Stop",
])
def test_the_windows_runner_follows_the_same_rule(needle):
    assert needle in PS_RUNNER.read_text(encoding="utf-8")


def test_the_windows_runner_checks_before_creating_folders_and_renames_after_stopping():
    text = PS_RUNNER.read_text(encoding="utf-8")
    assert text.index("$pendingDataDirRenames = @(") < text.index("foreach ($name in $requiredDataDirs)")
    assert text.index("& docker stop @running") < text.index("Move-Item -LiteralPath $pair[0]")
    assert text.index("Move-Item -LiteralPath $pair[0]") < text.index("$dockerArgs += @('up', '--detach', '--no-build', '--remove-orphans')")
