"""T-3322 (12 Nov 2026 05:36): the nightly full suite wrote its FAILED log into local-data/gate-logs/<sha8>, the folder
of the change-impact gate that had passed the same SHA, so the deploy of that SHA was refused on a passed gate.

The full suite now keeps its evidence in gate-logs/nightly-<sha8> and `mm nightly` reads it there. run-gate.sh runs here
in a throwaway git repo whose impact-gate.sh / release-gate.sh are stubs (a passed impact gate, then a failed full
suite of the same commit), off-market on a fixed clock. Fails on the old script: both runs wrote gate-logs/<sha8>."""
from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

pytestmark = pytest.mark.usefixtures("git_sandbox")   # T-1628: git runs only in a sandboxed environment
ROOT = Path(__file__).resolve().parents[2]
BASH = shutil.which("bash")
SUNDAY = "2026-11-15T10:00:00+05:30"   # off-market: the full suite is allowed


def _repo(tmp_path: Path) -> tuple[Path, str]:
    root = tmp_path / "repo"
    (root / "scripts").mkdir(parents=True)
    for name in ("run-gate.sh", "heavy-run.sh", "market_hours_guard.py", "mm_policy.py"):
        shutil.copy(ROOT / "scripts" / name, root / "scripts" / name)
    (root / "core" / "config").mkdir(parents=True)
    (root / "core" / "shared").mkdir()
    shutil.copy(ROOT / "core" / "config" / "market_calendar.json", root / "core" / "config" / "market_calendar.json")
    shutil.copy(ROOT / "core" / "config" / "session_schedule.yaml", root / "core" / "config" / "session_schedule.yaml")
    shutil.copy(ROOT / "core" / "shared" / "session.py", root / "core" / "shared" / "session.py")
    (root / "deploy").mkdir()
    shutil.copy(ROOT / "deploy" / "ops.conf", root / "deploy" / "ops.conf")
    (root / "scripts" / "impact-gate.sh").write_text(
        "#!/bin/bash\necho \"RELEASE GATE PASSED for ${1:0:8} (change-impact stub)\"\nexit 0\n", encoding="utf-8")
    (root / "scripts" / "release-gate.sh").write_text(
        "#!/bin/bash\necho '[FAIL] server (exit 1)'\necho \"RELEASE GATE FAILED for ${1:0:8}: server\"\nexit 1\n",
        encoding="utf-8")
    git = ["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "safe.directory=*"]
    subprocess.run(git + ["init", "-q", str(root)], check=True)
    subprocess.run(git + ["-C", str(root), "add", "-A"], check=True)
    subprocess.run(git + ["-C", str(root), "commit", "-qm", "fixture"], check=True)
    sha = subprocess.run(git + ["-C", str(root), "rev-parse", "HEAD"], check=True, capture_output=True,
                         text=True).stdout.strip()
    return root, sha


def _run(root: Path, tmp_path: Path, *args: str) -> subprocess.CompletedProcess:
    env = dict(os.environ, MM_TEST_CLOCK="1", MM_NOW=SUNDAY, GATE_RUNS=str(tmp_path / "runs"),
               GATE_SHM=str(tmp_path / "shm"), GATE_NO_SCOPE="1", MM_HEAVY_SLOT_HELD="1", MM_KEEP_CACHE="1",
               MM_GATE_NICED="1")
    (tmp_path / "shm").mkdir(exist_ok=True)
    return subprocess.run([BASH, str(root / "scripts" / "run-gate.sh"), *args], capture_output=True, text=True,
                          env=env, timeout=120)


def test_a_failed_full_suite_never_overwrites_the_passed_impact_gate_of_the_same_sha(tmp_path):
    root, sha = _repo(tmp_path)
    sha8 = sha[:8]
    r = _run(root, tmp_path, "--impact", sha)
    assert r.returncode == 0, r.stdout + r.stderr
    r = _run(root, tmp_path, sha)
    assert r.returncode == 1, r.stdout + r.stderr
    logs = root / "local-data" / "gate-logs"
    impact = (logs / sha8 / f"gate-{sha8}.log").read_text(encoding="utf-8")
    assert f"RELEASE GATE PASSED for {sha8}" in impact and "EXIT=0" in impact and "FAILED" not in impact
    full = (logs / f"nightly-{sha8}" / f"gate-{sha8}.log").read_text(encoding="utf-8")
    assert "mode: full suite" in full and f"RELEASE GATE FAILED for {sha8}" in full and "EXIT=1" in full


def test_mm_nightly_reads_the_full_suite_from_its_own_folder():
    mm = (ROOT / "scripts" / "mm.ps1").read_text(encoding="utf-8-sig")
    nightly = mm[mm.index("    'nightly' {"):mm.index("    'guards' {")]
    assert 'gate-logs\\nightly-$sha8\\gate-$sha8.log' in nightly
    assert 'gate-logs\\$sha8\\' not in nightly
