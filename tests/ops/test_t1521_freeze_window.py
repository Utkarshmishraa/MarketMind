"""T-1521: one change-freeze window (deploy/ops.conf FREEZE_START / FREEZE_END), read through one parser and checked on
every way into the full gate and the Linux deploy runner (fixed clock, MM_NOW).

Before: the window was written in ~8 places (the guard's own constant, release-gate.sh's 0815/1545 test with its own
holiday heredoc, mm.ps1 / Run-Docker / Migrate / Volume-Copy literals, a weekday-only Backup check); only run-gate.sh ran
the guard, so the pre-push hook, the collaboration release and a direct `release-gate.sh` ran the full gate in the
session, and run-docker.sh had no guard at all. Every script here runs in a throwaway repo copy; refused cases stop
before any work, and no allowed case starts a gate or Docker.
"""
from __future__ import annotations

import importlib.util
import os
import re
import shutil
import subprocess
from datetime import datetime
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("mm_policy_t1521", ROOT / "scripts" / "mm_policy.py")
policy = importlib.util.module_from_spec(spec)
spec.loader.exec_module(policy)
gspec = importlib.util.spec_from_file_location("mh_guard_t1521", ROOT / "scripts" / "market_hours_guard.py")
guard = importlib.util.module_from_spec(gspec)
gspec.loader.exec_module(guard)
BASH = shutil.which("bash")
needs_bash = pytest.mark.skipif(BASH is None, reason="bash is not installed")
CALENDAR = ROOT / "mia" / "config" / "market_calendar.json"
EARLY = "2026-10-23T08:20:00+05:30"      # Friday 23 Oct 2026, a trading day, 5 minutes into the freeze
NOON = "2026-10-23T12:00:00+05:30"
EVENING = "2026-10-23T16:00:00+05:30"


def _env(**extra):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GATE_IN_SESSION")}
    env.update(extra)
    return env


def _repo(tmp_path: Path, conf: str | None = None) -> Path:
    root = tmp_path / "repo"
    for rel in ("scripts/release-gate.sh", "scripts/market_hours_guard.py", "scripts/mm_policy.py",
                "deploy/docker/run-docker.sh", "deploy/docker/environments.json", "mia/config/market_calendar.json"):
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / rel, root / rel)
    (root / "deploy" / "ops.conf").write_text(conf if conf is not None else (ROOT / "deploy" / "ops.conf").read_text(
        encoding="utf-8"), encoding="utf-8")
    return root


# ---- one parser, one reading of the window ----------------------------------------------------------------------
def test_freeze_window_parser_keeps_the_bash_rules(tmp_path):
    # the same lines deploy/docker/tests/Test-ChangeFreezeHold.ps1 gives Read-MmOpsConf (its PowerShell twin)
    f = tmp_path / "parse.conf"
    f.write_text("A=plain\nB=\"two words\"  # c\nC='single'\nD=x # comment\nE=a#b\n  F= spaced \nlower=no\n# G=commented\n",
                 encoding="utf-8")
    conf = policy.load_conf(f)
    assert {k: conf[k] for k in "ABCDEF"} == {"A": "plain", "B": "two words", "C": "single", "D": "x", "E": "a#b",
                                              "F": "spaced"}
    assert "lower" not in conf and "G" not in conf


@pytest.mark.parametrize("text, window", [
    ("FREEZE_START=13:00\nFREEZE_END=\"14:00\"  # quoted\n", ("13:00", "14:00")),
    ("FREEZE_START=8:15\nFREEZE_END=15:45\n", policy.FREEZE_FAIL_SAFE),        # not HH:MM
    ("FREEZE_START=15:45\nFREEZE_END=08:15\n", policy.FREEZE_FAIL_SAFE),       # start after end
    ("# no window\n", policy.FREEZE_FAIL_SAFE),                                # missing: no default copy anywhere
])
def test_freeze_window_from_ops_conf_or_the_whole_trading_day(tmp_path, text, window):
    f = tmp_path / "ops.conf"
    f.write_text(text, encoding="utf-8")
    assert policy.freeze_window(policy.load_conf(f)) == window
    assert policy.FREEZE_FAIL_SAFE == ("00:00", "23:59")
    assert "FREEZE_START" not in policy.DEFAULTS and "FREEZE_END" not in policy.DEFAULTS   # the stale 08:30 default


def test_freeze_window_editing_ops_conf_moves_the_guard(tmp_path):
    root = _repo(tmp_path, "FREEZE_START=13:00\nFREEZE_END=14:00\nCALENDAR_FILE=mia/config/market_calendar.json\n")
    args = ["python3", str(root / "scripts" / "market_hours_guard.py"), "release gate"]
    assert subprocess.run(args, env=_env(MM_NOW=NOON), capture_output=True, text=True).returncode == 0
    held = subprocess.run(args, env=_env(MM_NOW="2026-10-23T13:30:00+05:30"), capture_output=True, text=True)
    assert held.returncode == 2 and "REFUSED: no release gate 13:00-14:00 IST" in held.stderr
    broken = _repo(tmp_path / "b", "FREEZE_START=oops\n")
    late = subprocess.run(["python3", str(broken / "scripts" / "market_hours_guard.py"), "release gate"],
                          env=_env(MM_NOW="2026-10-23T20:00:00+05:30"), capture_output=True, text=True)
    assert late.returncode == 2 and "whole trading day is held" in late.stderr


@pytest.mark.parametrize("now, held", [(EARLY, True), (NOON, True), (EVENING, False), ("2026-10-23T08:14:00+05:30", False)])
def test_freeze_window_held_flag(now, held):
    out = subprocess.run(["python3", str(ROOT / "scripts" / "market_hours_guard.py"), "--held"], env=_env(MM_NOW=now),
                         capture_output=True, text=True)
    assert out.returncode == (0 if held else 1) and out.stdout == out.stderr == ""
    assert guard.hold(datetime.fromisoformat(now), CALENDAR)[0] is held


# ---- every way into the full gate --------------------------------------------------------------------------------
@needs_bash
@pytest.mark.parametrize("now", [EARLY, NOON])
@pytest.mark.parametrize("args, what", [([], "release gate"), (["--area", "client"], "release gate --area client")])
def test_freeze_window_release_gate_refuses_a_direct_call(tmp_path, now, args, what):
    # the pre-push hook, collaboration.py and collaboration-wsl-check.sh call release-gate.sh directly
    root = _repo(tmp_path)
    out = subprocess.run([BASH, str(root / "scripts" / "release-gate.sh"), *args, "HEAD"], env=_env(MM_NOW=now),
                         capture_output=True, text=True, timeout=60)
    assert out.returncode == 2 and f"REFUSED: no {what} 08:15-15:45 IST on trading days" in out.stderr, out.stderr
    assert "[PASS]" not in out.stdout and "[FAIL]" not in out.stdout   # refused before any job


def test_freeze_window_release_gate_has_no_copy_of_the_window():
    gate = (ROOT / "scripts" / "release-gate.sh").read_text(encoding="utf-8")
    top = gate.split("MIA_PY=", 1)[0]
    assert 'python3 "$REPO/scripts/market_hours_guard.py" "release gate' in top           # before any work
    assert 'if [ "$GATE_AREA" = all ] || [ "$GATE_AREA" = client ]; then' in top           # python/ops stay allowed
    assert 'python3 "$REPO/scripts/market_hours_guard.py" --held && GATE_MARKET_HOURS=1' in gate
    assert not re.search(r"0815|1545|market_calendar\.json", gate)                         # no second rule or calendar


def test_freeze_window_pre_push_goes_through_wsl_run():
    hook = (ROOT / ".githooks" / "pre-push").read_text(encoding="utf-8")
    calls = [line.strip() for line in hook.splitlines() if re.search(r'bash "\$w?root/scripts/', line)]
    assert len(calls) == 2 and all('scripts/wsl-run.sh" "$' in c for c in calls), calls


# ---- the Linux deploy runner ---------------------------------------------------------------------------------------
@needs_bash
@pytest.mark.parametrize("action", ["up", "build", "rollback", "down"])
def test_freeze_window_run_docker_refuses_in_the_freeze(tmp_path, action):
    root = _repo(tmp_path)
    env = _env(MM_NOW=EARLY, MARKETMIND_HOME=str(tmp_path / "home"), MARKETMIND_DATA_ROOT=str(tmp_path / "data"))
    out = subprocess.run([BASH, str(root / "deploy" / "docker" / "run-docker.sh"), action], env=env,
                         capture_output=True, text=True, timeout=60)
    assert out.returncode != 0 and f"REFUSED: no run-docker {action} 08:15-15:45 IST" in out.stderr, out.stderr
    assert not (tmp_path / "home").exists()   # nothing prepared, built or recorded


@needs_bash
def test_freeze_window_run_docker_after_the_close_reaches_its_own_checks(tmp_path):
    root = _repo(tmp_path)
    env = _env(MM_NOW=EVENING, MARKETMIND_HOME=str(tmp_path / "home"), MARKETMIND_DATA_ROOT=str(tmp_path / "data"))
    out = subprocess.run([BASH, str(root / "deploy" / "docker" / "run-docker.sh"), "up"], env=env,
                         capture_output=True, text=True, timeout=60)
    assert "REFUSED" not in out.stderr and "missing" in out.stderr   # the data-directory check, before any docker call
