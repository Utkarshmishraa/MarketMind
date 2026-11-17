"""T-2632: scripts/win-script-tests.sh runs the Windows PowerShell script tests a few at a time.

The tests that take a Run-Docker lock, run the nightly snapshot / compaction / retention or the volume copy scripts form
one serial group (one after another, never two at once, each named with its reason); the rest run in a bounded pool.
Every test the runner knew before still runs, keeps its own log section and exit code, and one failing (or missing) test
still fails the job, naming it. A fake powershell.exe and wslpath on PATH: no Windows, no timing assertions."""
from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

pytestmark = pytest.mark.usefixtures("git_sandbox")   # T-1628: the runner's copy is a git repo, so git runs sandboxed

ROOT = Path(__file__).resolve().parents[2]
RUNNER = ROOT / "scripts" / "win-script-tests.sh"
TESTS_DIR = ROOT / "deploy" / "docker" / "tests"
BASH = shutil.which("bash")

# every script the runner ran on 1 Nov 2026, before T-2632 (one after another)
KNOWN_BEFORE = [
    "Test-AgentWorktrees.ps1", "Test-BuildCache.ps1", "Test-ChangeFreezeHold.ps1", "Test-CopyBackupToDrive.ps1",
    "Test-DeployEvidence.ps1", "Test-DeployImages.ps1", "Test-DesiredStack.ps1", "Test-DockerFootprint.ps1",
    "Test-ImageScanTemp.ps1", "Test-MirrorArchive.ps1", "Test-MmAi.ps1", "Test-NightlyCompact.ps1",
    "Test-NightlySnapshotEngineDrop.ps1", "Test-NightlySnapshotHold.ps1", "Test-NightlySnapshotSchedule.ps1",
    "Test-NightlySnapshotStderr.ps1", "Test-RunDockerCaptureHold.ps1", "Test-RunDockerLock.ps1",
    "Test-SnapshotRetention.ps1", "Test-TaskTimes.ps1", "Test-VolumeMigrationHold.ps1",
]
# a test that starts one of these (or takes the lock itself) shares the lock, the snapshot or the volume copy
SERIAL_MARKERS = ("RunDockerLock.ps1", "Enter-RunDockerLock", "Nightly-Snapshot.ps1", "Nightly-Compact.ps1",
                  "Snapshot-Retention.ps1", "Volume-Copy.ps1", "Migrate-ToVolumes.ps1", "Copy-BackupToDrive.ps1")
# named by the scan but runs none of them (stays in the pool), with the reason
POOL_DESPITE_MARKER = {
    "Test-ChangeFreezeHold.ps1": "only reads Volume-Copy.ps1 / Migrate-ToVolumes.ps1 source text (no freeze literal); runs neither",
    "Test-ExternalCopyGuard.ps1": "dot-sources DataVolumes.ps1 and reads Volume-Copy.ps1 source text on temp folders; runs no copy",
    "Test-DeployNotStarted.ps1": "dot-sources RunDockerLock.ps1 for its exit-code value only; Run-Docker is stubbed, no lock is taken",
}


def serial_group() -> dict[str, str]:
    text = RUNNER.read_text(encoding="utf-8")
    block = re.search(r"^SERIAL=\(\n(.*?)^\)", text, re.S | re.M)
    assert block, "win-script-tests.sh has no SERIAL=( ... ) group"
    rows = re.findall(r'^\s*"([^"|]+)\|([^"]*)"\s*$', block.group(1), re.M)
    assert rows and len(rows) == len([ln for ln in block.group(1).splitlines() if ln.strip()]), block.group(1)
    return {name: reason.strip() for name, reason in rows}


def test_every_script_known_before_is_still_run():
    present = sorted(p.name for p in TESTS_DIR.glob("Test-*.ps1"))
    missing = [n for n in KNOWN_BEFORE if n not in present]
    assert missing == [], f"Windows script tests gone since T-2632 (retire them on purpose and update this list): {missing}"
    runner = RUNNER.read_text(encoding="utf-8")
    assert 'for f in "$TREE"/deploy/docker/tests/Test-*.ps1; do' in runner   # none named = every one, as before


def test_serial_group_members_are_named_with_their_reason():
    group = serial_group()
    for name, reason in group.items():
        assert (TESTS_DIR / name).is_file(), f"serial member {name} is not a test file"
        assert len(reason) >= 15, f"serial member {name} needs its reason"
    should = sorted(p.name for p in TESTS_DIR.glob("Test-*.ps1")
                    if any(m in p.read_text(encoding="utf-8", errors="replace") for m in SERIAL_MARKERS))
    assert should, "the scan found no lock / snapshot / volume-copy test"
    assert [n for n in POOL_DESPITE_MARKER if n in group or n not in should] == [], "stale pool exception"
    assert [n for n in should if n not in group and n not in POOL_DESPITE_MARKER] == [], "these tests share the Run-Docker lock, the nightly snapshot or the volume copy: add them to SERIAL in win-script-tests.sh"


FAKE_PS = """#!/usr/bin/env bash
# the fake powershell.exe: -Command prints the Windows temp folder; -File <script> logs start/end and exits with the
# script's EXIT=<n> line (default 0)
if [ "${3:-}" = -Command ]; then echo "$FAKE_WINTMP"; exit 0; fi
f=""; prev=""; for a in "$@"; do [ "$prev" = -File ] && f="$a"; prev="$a"; done
n="$(basename "$f")"
echo "start $n" >>"$FAKE_EVENTS"
echo "output of $n"
sleep 0.2
rc="$(sed -n 's/^EXIT=//p' "$f" | head -1)"
echo "end $n" >>"$FAKE_EVENTS"
exit "${rc:-0}"
"""


def _fixture(tmp_path: Path, scripts: dict[str, str]):
    tree = tmp_path / "tree"
    (tree / "deploy" / "docker" / "tests").mkdir(parents=True)
    for name, body in scripts.items():
        (tree / "deploy" / "docker" / "tests" / name).write_text(body, encoding="utf-8")
    for d in ("scripts", "core/config", "core/shared", "ai/requirements"):
        (tree / d).mkdir(parents=True, exist_ok=True)
    (tree / "core" / "shared" / "session.py").write_text("", encoding="utf-8")
    (tree / "ai" / "requirements" / "x.txt").write_text("", encoding="utf-8")
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    (bin_ / "powershell.exe").write_text(FAKE_PS, encoding="utf-8")
    (bin_ / "wslpath").write_text('#!/usr/bin/env bash\necho "$2"\n', encoding="utf-8")
    for f in bin_.iterdir():
        f.chmod(0o755)
    wintmp = tmp_path / "wintmp"
    wintmp.mkdir()
    return tree, bin_, wintmp


def _run(tmp_path, tree, bin_, wintmp, args=(), jobs="3"):
    env = dict(os.environ)   # the git_sandbox environment (scripts/git_env.py): no GIT_* redirects, a temp HOME
    env.update(PATH=f"{bin_}:{env.get('PATH', '/usr/bin:/bin')}", GATE_POWERSHELL=str(bin_ / "powershell.exe"),
               FAKE_WINTMP=str(wintmp), FAKE_EVENTS=str(tmp_path / "events.txt"), WIN_PS_JOBS=jobs)
    (tmp_path / "events.txt").write_text("", encoding="utf-8")
    log = tmp_path / "detail.log"
    out = subprocess.run([BASH, str(RUNNER), str(tree), str(log), *args], capture_output=True, text=True, env=env,
                         timeout=120)
    events = (tmp_path / "events.txt").read_text(encoding="utf-8").split("\n")
    return out, log.read_text(encoding="utf-8"), [e for e in events if e]


def _sections(log: str) -> dict[str, list[str]]:
    sec, cur = {}, None
    for line in log.splitlines():
        if line.startswith("== "):
            cur = line[3:]
            sec[cur] = []
        elif cur:
            sec[cur].append(line)
    return sec


@pytest.mark.parametrize("jobs", ["3", "1"])
def test_every_script_runs_once_with_its_own_log_and_the_serial_group_never_overlaps(tmp_path, jobs):
    tree, bin_, wintmp = _fixture(tmp_path, {n: f"# {n}\n" for n in KNOWN_BEFORE})
    out, log, events = _run(tmp_path, tree, bin_, wintmp, jobs=jobs)
    assert out.returncode == 0, out.stdout + out.stderr
    assert f"[PASS] Windows script tests — {len(KNOWN_BEFORE)} scripts passed" in out.stdout
    assert sorted(e[6:] for e in events if e.startswith("start ")) == sorted(KNOWN_BEFORE)   # each exactly once
    sec = _sections(log)
    assert list(sec) == sorted(KNOWN_BEFORE)   # in the order given (the glob's), one section each
    for name, lines in sec.items():
        assert lines == [f"output of {name}"], (name, lines)   # its own output, nobody else's
    serial = set(serial_group())
    running: set[str] = set()
    for e in events:
        kind, name = e.split(" ", 1)
        if name not in serial:
            continue
        if kind == "start":
            assert not running, f"serial tests overlapped: {name} started while {running} ran"
            running.add(name)
        else:
            running.discard(name)
    assert not list((wintmp).iterdir()), "the Windows temp copy is left behind"


@pytest.mark.parametrize("jobs", ["3", "1"])
def test_a_failing_or_missing_script_fails_the_job_naming_it(tmp_path, jobs):
    scripts = {"Test-Alpha.ps1": "# ok\n", "Test-Beta.ps1": "EXIT=1\n", "Test-RunDockerLock.ps1": "EXIT=3\n",
               "Test-Gamma.ps1": "# ok\n"}
    tree, bin_, wintmp = _fixture(tmp_path, scripts)
    args = [f"deploy/docker/tests/{n}" for n in scripts] + ["deploy/docker/tests/Test-Gone.ps1"]
    out, log, _ = _run(tmp_path, tree, bin_, wintmp, args, jobs=jobs)
    assert out.returncode == 1
    assert "  Test-Beta.ps1 failed" in out.stdout and "  Test-RunDockerLock.ps1 failed" in out.stdout
    assert "  Test-Gone.ps1 missing" in out.stdout
    assert "Test-Alpha.ps1 failed" not in out.stdout and "Test-Gamma.ps1 failed" not in out.stdout
    assert "[FAIL] Windows script tests — 3 of 5 scripts failed" in out.stdout
    sec = _sections(log)
    assert list(sec) == ["Test-Alpha.ps1", "Test-Beta.ps1", "Test-RunDockerLock.ps1", "Test-Gamma.ps1", "Test-Gone.ps1"]
    assert sec["Test-Beta.ps1"] == ["output of Test-Beta.ps1"]
    assert sec["Test-Gone.ps1"] == ["MISSING: deploy/docker/tests/Test-Gone.ps1"]
