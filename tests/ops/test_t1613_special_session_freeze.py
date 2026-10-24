"""T-1613 / G9: the change-freeze guards hold a special session with the same lead time as a regular day.

Muhurat Sun 8 Nov 2026 (NSE/FAOP/76940, NSE/CMTR/76941): pre-open 14:05, cash open 14:20, trading to 15:50. ops.conf
FREEZE_START=CM_CAS.open-60m / FREEZE_END=FO.close+5m resolve to 13:20 and 15:45, widened to the session's 15:50 end.
Fails on the T-1613 code: it held only the bare span 14:05-15:50, so a full gate or deploy at 13:00-14:05 ran into the
pre-open with cold services, and the three checkers each had their own weekday/holiday rule.
Python: scripts/market_hours_guard.py (release gate and run-docker.sh) through mm_policy.day_window.
Windows: deploy/docker/MarketHoursHold.ps1 Get-ChangeFreezeHold asks the same guard (run when pwsh is available).
"""
import importlib.util
import os
import shutil
import subprocess
import sys
from datetime import date, datetime
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


policy = _load("mm_policy_t1613", ROOT / "scripts" / "mm_policy.py")
guard = _load("mh_guard_t1613", ROOT / "scripts" / "market_hours_guard.py")
CALENDAR = ROOT / "mia" / "config" / "market_calendar.json"


def ist(text: str) -> datetime:
    return datetime.fromisoformat(f"{text}+05:30")


@pytest.mark.parametrize("clock,held", [("10:00", False), ("13:19", False), ("13:20", True), ("14:04", True),
                                        ("14:05", True), ("15:49", True), ("15:50", False)])
def test_gate_guard_holds_the_muhurat_session_with_its_lead(clock, held):
    got, why, answer = guard.hold(ist(f"2026-11-08T{clock}:00"), CALENDAR)
    assert got is held, why
    assert (answer["start"], answer["end"]) == ("13:20", "15:50") and "special session 14:05-15:50" in why


def test_guard_command_refuses_inside_the_muhurat_freeze():
    env = {k: v for k, v in os.environ.items() if not k.startswith("GATE_IN_SESSION")}
    script = str(ROOT / "scripts" / "market_hours_guard.py")
    runs = {t: subprocess.run([sys.executable, script, "--held"], env={**env, "MM_NOW": f"2026-11-08T{t}:00+05:30"},
                              capture_output=True, text=True, timeout=60).returncode for t in ("13:30", "16:00")}
    assert runs == {"13:30": 0, "16:00": 1}


def test_regular_days_keep_the_regular_window():
    assert guard.hold(ist("2026-11-09T08:20:00"), CALENDAR)[0] is True        # Monday, inside 08:15-15:45
    assert guard.hold(ist("2026-11-09T15:46:00"), CALENDAR)[0] is False
    assert guard.hold(ist("2026-11-07T12:00:00"), CALENDAR)[0] is False       # Saturday
    reader = policy.session_reader(policy.load_conf(root=ROOT), ROOT)
    w = policy.day_window(date(2026, 11, 9), "CM_CAS.open-60m", "FO.close+5m", reader, ROOT)
    assert (w["start"], w["end"], w["verified"]) == ("08:15", "15:45", True)


def test_pending_or_unknown_days_fail_safe():
    reader = policy.session_reader(policy.load_conf(root=ROOT), ROOT)
    unknown = policy.day_window(date(2027, 1, 4), "CM_CAS.open-60m", "FO.close+5m", reader, ROOT)   # no 2027 calendar
    assert unknown["session"] is True and unknown["verified"] is False and unknown["state"] == "UNKNOWN"
    no_reader = policy.day_window(date(2026, 11, 9), "CM_CAS.open-60m", "FO.close+5m", None, ROOT)
    assert (no_reader["session"], no_reader["start"], no_reader["end"]) == (True, "00:00", "23:59")


def test_windows_hold_asks_the_same_rule():
    hold = ROOT / "deploy" / "docker" / "MarketHoursHold.ps1"
    text = hold.read_text(encoding="utf-8")
    assert "market_hours_guard.py" in text and "--json" in text
    assert "Get-SpecialSessionSpan" not in text and "AddMinutes(330)" not in text and "session_span:" not in text
    exe = shutil.which("pwsh")   # Windows PowerShell from WSL would get Linux paths
    if exe is None:
        pytest.skip("PowerShell not available here; the source check above still runs")
    for clock, held in (("2026-11-08T13:19:00+05:30", "False"), ("2026-11-08T13:20:00+05:30", "True"),
                        ("2026-11-08T15:49:00+05:30", "True"), ("2026-11-08T15:50:00+05:30", "False")):
        script = f". '{hold}'; (Get-ChangeFreezeHold -Now '{clock}').Held"
        r = subprocess.run([exe, "-NoProfile", "-Command", script], capture_output=True, text=True, timeout=60)
        assert r.stdout.strip() == held, (clock, r.stdout, r.stderr)
