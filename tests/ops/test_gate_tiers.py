"""Owner 24 Oct 2026: "lets optimize our all gates ... avoid heavy gates while developing ... time is of essence".

Three tiers, written once in docs/PROCESS.md "Test tiers" and docs/COMMANDS.md: while developing only the targeted tests
of the changed area (plus the always-run architecture lane); a push to develop runs scripts/dev-gate.sh; a release
(develop -> main, before a deploy) runs ONE lean full gate. The last full gate before this change (b8f013fb, GATE_JOBS=16
at 450 MB a slot) took the VM to 76 % memory, so the gate now sizes its slots from free memory after a reserve for the
live stack, starts no new job while memory is low, and hands the page cache back when it ends."""
from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
HEAVY = ROOT / "scripts" / "heavy-run.sh"
GATE = (ROOT / "scripts" / "release-gate.sh").read_text(encoding="utf-8")
BASH = shutil.which("bash")
linux = pytest.mark.skipif(BASH is None or os.name == "nt", reason="needs bash on Linux (the gate runs in WSL)")


def _env(tmp_path: Path, avail_mb: int, conf: str = "GATE_MB_PER_SLOT=750\nGATE_MAX_JOBS=10\nGATE_MEM_RESERVE_MB=2048\nGATE_MIN_FREE_MB=1024\n"):
    (tmp_path / "ops.conf").write_text(conf, encoding="utf-8")
    (tmp_path / "meminfo").write_text(f"MemTotal: 14000000 kB\nMemAvailable: {avail_mb * 1024} kB\n", encoding="utf-8")
    return {**os.environ, "MM_OPS_CONF": str(tmp_path / "ops.conf"), "MM_MEMINFO": str(tmp_path / "meminfo")}


@linux
@pytest.mark.parametrize("avail_mb, cap, want", [(10240, 16, 10), (6000, 16, 5), (2048, 16, 3), (40000, 16, 10),
                                                    (6000, 4, 4)])
def test_gate_slots_fit_free_memory_after_the_reserve(tmp_path, avail_mb, cap, want):
    out = subprocess.run([BASH, "-c", f'source "{HEAVY}"; heavy_gate_jobs {cap}'], env=_env(tmp_path, avail_mb),
                         capture_output=True, text=True, check=True)
    assert out.stdout.strip() == str(want)


@linux
@pytest.mark.parametrize("avail_mb, floor, low", [(900, 1024, True), (2000, 1024, False), (100, 0, False)])
def test_memory_low_below_the_floor_only(tmp_path, avail_mb, floor, low):
    env = _env(tmp_path, avail_mb, f"GATE_MIN_FREE_MB={floor}\n")
    rc = subprocess.run([BASH, "-c", f'source "{HEAVY}"; heavy_mem_low'], env=env).returncode
    assert (rc == 0) is low


def test_the_gate_sizes_from_the_one_memory_helper_and_its_values_are_registered():
    assert 'heavy_gate_jobs "$GATE_JOBS"' in GATE and "GATE_SLOT_MB" not in GATE
    conf = (ROOT / "deploy" / "ops.conf").read_text(encoding="utf-8")
    registry = (ROOT / "mia" / "config" / "settings_registry.yaml").read_text(encoding="utf-8")
    for key in ("GATE_MB_PER_SLOT", "GATE_MAX_JOBS", "GATE_MEM_RESERVE_MB", "GATE_MIN_FREE_MB"):
        assert re.search(rf"^{key}=\d+$", conf, re.M), key
        assert f"key: {key}" in registry, key
    for key in ("GATE_MEMORY_HIGH", "GATE_MEMORY_MAX"):
        assert re.search(rf"^{key}=\d+G$", conf, re.M), key
        assert f"key: {key}" in registry, key


START = "# ---------------------------------------------------------------- scheduler\n"
END = "T_PAR=$(date +%s)\n"


def _schedule(tmp_path: Path, avail_mb: int) -> list[str]:
    log = tmp_path / "events.log"
    (tmp_path / "meminfo").write_text(f"MemAvailable: {avail_mb * 1024} kB\n", encoding="utf-8")
    lines = ["set -uo pipefail", "GATE_JOBS=4 GATE_MIN_FREE_MB=1024", f'MM_MEMINFO="{tmp_path}/meminfo"',
             f'RES="{tmp_path}/res"; TMPS="{tmp_path}/tmp"; mkdir -p "$RES" "$TMPS"',
             "declare -A JW=() JD=() JC=() JL=() JS=() JT0=() JT1=() PIDJ=() JNICE=() JE=()", "ORDER=()",
             "read_result() { :; }"]
    for jid, cmd in (("A", f'echo A-start >>"{log}"; sleep 1; echo A-end >>"{log}"'), ("B", f'echo B-start >>"{log}"')):
        lines += [f"ORDER+=({jid}); JW[{jid}]=1; JD[{jid}]=''; JS[{jid}]=pending; JL[{jid}]={jid}",
                  f"JC[{jid}]='" + cmd.replace("'", "'\\''") + "'"]
    script = "\n".join(lines) + "\n" + GATE[GATE.index(START):GATE.index(END)]
    out = subprocess.run([BASH, "-c", script], capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr
    return log.read_text().split()


@linux
def test_low_memory_holds_new_jobs_until_a_running_one_ends(tmp_path):
    assert _schedule(tmp_path, 500) == ["A-start", "A-end", "B-start"]


@linux
def test_enough_memory_runs_jobs_side_by_side(tmp_path):
    events = _schedule(tmp_path, 8000)
    assert events.index("B-start") < events.index("A-end"), events


def test_a_gate_run_hands_the_page_cache_back_once():
    run_gate = (ROOT / "scripts" / "run-gate.sh").read_text(encoding="utf-8")
    wsl_run = (ROOT / "scripts" / "wsl-run.sh").read_text(encoding="utf-8")
    assert 'deploy/docker/wsl-cache-drop.sh" --always' in run_gate and '"${MM_WSL_RUN:-0}" = 1 ]' in run_gate
    assert "MM_WSL_RUN=1 bash" in wsl_run and "wsl-cache-drop.sh" in wsl_run   # wsl-run.sh reclaims after its script


def test_the_gate_runs_under_a_memory_scope_when_the_cgroup_has_one_and_shares_one_tree():
    run_gate = (ROOT / "scripts" / "run-gate.sh").read_text(encoding="utf-8")
    assert 'read -r _hi _max <<<"$(heavy_gate_memory)"' in run_gate   # owner 29 Oct: sized from the WSL limit
    assert 'systemd-run --scope --quiet -p "MemoryHigh=${_hi}M" -p "MemoryMax=${_max}M"' in run_gate
    assert "grep -qw memory" in run_gate and '"${scope[@]}" bash scripts/release-gate.sh' in run_gate
    # one extraction of the commit; web/ is a hard-link copy; one shared Next cache (worker caps: test_t1665_memory_guard)
    assert 'archive "$COMMIT" | tar -x -C "$WORK"' in GATE and 'tar -x -C "$WEB"' not in GATE
    assert 'cp -al "$WORK/." "$WEB/"' in GATE
    assert 'ln -sfn "$NEXT_CACHE" "$WEB_C/.next/cache"' in GATE


def test_the_three_tiers_are_written_once_and_the_dev_gate_keeps_its_architecture_lane():
    process = (ROOT / "docs" / "PROCESS.md").read_text(encoding="utf-8")
    assert "## 5b. Test tiers" in process
    for tier in ("While developing", "Push to `develop`", "Release"):
        assert tier in process, tier
    dev = (ROOT / "scripts" / "dev-gate.sh").read_text(encoding="utf-8")
    assert 'bash "$WORK/src/scripts/guards.sh" "$WORK/src"' in dev   # T-1704: the lane is the guard manifest
    manifest = (ROOT / "tests" / "guards.txt").read_text(encoding="utf-8").split()
    for guard in ("tests/ops/architecture", "mia/orchestrator/tests/test_settings_registry.py",
                  "mia/orchestrator/tests/test_t400_no_test_limits.py", "tests/ops/test_t1530_one_set_per_concept.py"):
        assert guard in manifest, guard
    claude = (ROOT / "CLAUDE.md").read_text(encoding="utf-8")
    assert "mm-live-check" in claude and "visual-regression baseline" not in claude
