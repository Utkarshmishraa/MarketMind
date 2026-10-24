"""T-1494: run-gate.sh and precheck.sh (client) refuse the 08:15-15:45 IST change freeze themselves (fixed clock).

Before, only `mm gate` refused; `bash scripts/run-gate.sh` straight from WSL ran the whole gate beside the live stack.
The scripts run in a throwaway git repo whose release-gate.sh is a stub, so a missing guard can never start a real gate.
"""
import importlib.util
import os
import shutil
import subprocess
from datetime import datetime
from pathlib import Path

import pytest

pytestmark = pytest.mark.usefixtures("git_sandbox")   # T-1628: git runs only in a sandboxed environment
ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("mh_guard_t1494", ROOT / "scripts" / "market_hours_guard.py")
guard = importlib.util.module_from_spec(spec)
spec.loader.exec_module(guard)
CALENDAR = ROOT / "mia" / "config" / "market_calendar.json"

TRADING_NOON = "2026-10-23T12:00:00+05:30"     # Friday, not a listed holiday


def _repo(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    (root / "scripts").mkdir(parents=True)
    (root / "mia" / "config").mkdir(parents=True)
    for name in ("run-gate.sh", "precheck.sh", "market_hours_guard.py", "mm_policy.py"):
        if (ROOT / "scripts" / name).exists():
            shutil.copy(ROOT / "scripts" / name, root / "scripts" / name)
    shutil.copy(CALENDAR, root / "mia" / "config" / "market_calendar.json")
    shutil.copy(ROOT / "mia" / "market_schedule.py", root / "mia" / "market_schedule.py")          # G9: the one reader
    shutil.copy(ROOT / "mia" / "config" / "session_schedule.yaml", root / "mia" / "config" / "session_schedule.yaml")
    (root / "deploy").mkdir()
    shutil.copy(ROOT / "deploy" / "ops.conf", root / "deploy" / "ops.conf")   # T-1521: the window's one source
    (root / "scripts" / "release-gate.sh").write_text("#!/bin/bash\necho STUB-GATE-RAN\ntouch \"$(dirname \"$0\")/../ran\"\n"
                                                      "echo 'RELEASE GATE PASSED for stub'\n", encoding="utf-8")
    git = ["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "safe.directory=*"]
    subprocess.run(git + ["init", "-q", str(root)], check=True)
    subprocess.run(git + ["-C", str(root), "add", "-A"], check=True)
    subprocess.run(git + ["-C", str(root), "commit", "-qm", "fixture"], check=True)
    return root


def _env(**extra):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GATE_IN_SESSION")}
    env.update(extra)
    return env


def test_gate_market_hours_run_gate_refuses_noon_on_a_trading_day(tmp_path):
    root = _repo(tmp_path)
    r = subprocess.run(["bash", str(root / "scripts" / "run-gate.sh")], capture_output=True, text=True,
                       env=_env(MM_NOW=TRADING_NOON), timeout=60)
    assert r.returncode == 2
    assert "REFUSED: no release gate 08:15-15:45 IST on trading days" in r.stderr
    assert "GATE_IN_SESSION=1" in r.stderr
    assert not (root / "ran").exists()


def test_gate_market_hours_override_needs_a_reason_and_is_logged(tmp_path):
    root = _repo(tmp_path)
    no_reason = subprocess.run(["bash", str(root / "scripts" / "run-gate.sh")], capture_output=True, text=True,
                               env=_env(MM_NOW=TRADING_NOON, GATE_IN_SESSION="1"), timeout=60)
    assert no_reason.returncode == 2 and not (root / "ran").exists()
    ok = subprocess.run(["bash", str(root / "scripts" / "run-gate.sh")], capture_output=True, text=True,
                        env=_env(MM_NOW=TRADING_NOON, GATE_IN_SESSION="1", GATE_IN_SESSION_REASON="hotfix proof",
                                 GATE_RUNS=str(tmp_path / "runs")),   # T-1561: its own lock, not a running gate's
                        timeout=60)
    assert ok.returncode == 0 and (root / "ran").exists(), ok.stdout + ok.stderr
    assert "IN-SESSION OVERRIDE" in ok.stderr
    row = (root / "local-data" / "gate-logs" / "in-session.tsv").read_text(encoding="utf-8").strip()
    assert row == "2026-10-23T12:00:00+05:30\trelease gate\thotfix proof"


def test_gate_market_hours_precheck_client_refused_python_not(tmp_path):
    root = _repo(tmp_path)
    for what in ("client", "all"):
        r = subprocess.run(["bash", str(root / "scripts" / "precheck.sh"), what], capture_output=True, text=True,
                           env=_env(MM_NOW=TRADING_NOON), timeout=60)
        assert r.returncode == 2 and f"REFUSED: no precheck {what}" in r.stderr, r.stdout + r.stderr
        assert "precheck logs:" not in r.stdout       # refused before any work
    r = subprocess.run(["bash", str(root / "scripts" / "precheck.sh"), "python"], capture_output=True, text=True,
                       env=_env(MM_NOW=TRADING_NOON, PATH="/usr/bin:/bin"), timeout=120)
    assert "REFUSED" not in r.stderr and "precheck logs:" in r.stdout


@pytest.mark.parametrize("now, held", [
    ("2026-10-23T08:14:00+05:30", False), ("2026-10-23T08:15:00+05:30", True), ("2026-10-23T15:44:00+05:30", True),
    ("2026-10-23T15:45:00+05:30", False), ("2026-10-24T12:00:00+05:30", False),   # Saturday
    ("2026-10-20T12:00:00+05:30", False),                                          # listed NSE holiday
    ("2026-10-23T06:30:00+00:00", True),                                           # 12:00 IST given in UTC
])
def test_gate_market_hours_rule(now, held):
    assert guard.hold(datetime.fromisoformat(now), CALENDAR)[0] is held


def test_gate_market_hours_unreadable_or_other_year_calendar_holds_every_weekday(tmp_path):
    bad = tmp_path / "cal.json"
    bad.write_text("{not json", encoding="utf-8")
    assert guard.hold(datetime.fromisoformat("2026-10-20T12:00:00+05:30"), bad)[0] is True
    bad.write_text('{"year": 2025, "holidays": ["2026-10-20"]}', encoding="utf-8")
    assert guard.hold(datetime.fromisoformat("2026-10-20T12:00:00+05:30"), bad)[0] is True


def test_gate_market_hours_window_is_the_ops_conf_window():
    # T-1521 / G9: the guard has no copy of the window; ops.conf anchors resolve to 08:15-15:45 on a regular day, and
    # mm.ps1 asks the same rule (deploy/docker/tests/Test-ChangeFreezeHold.ps1)
    conf = guard.policy.load_conf()
    assert (conf["FREEZE_START"], conf["FREEZE_END"]) == ("CM_CAS.open-60m", "FO.close+5m")
    answer = guard.hold(datetime.fromisoformat("2026-10-23T12:00:00+05:30"))[2]
    assert (answer["start"], answer["end"]) == ("08:15", "15:45")
    assert not hasattr(guard, "START") and not hasattr(guard, "IST")
    assert "Get-ChangeFreezeHold" in (ROOT / "scripts" / "mm.ps1").read_text(encoding="utf-8")
