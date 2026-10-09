"""R-095 P0: launch-time recorder / ban-list start and the 08:35 pre-open check. Pure planning, nothing is started."""
from __future__ import annotations

import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import launch_tasks  # noqa: E402
import mm_policy  # noqa: E402

IST = timezone(timedelta(hours=5, minutes=30))
CONF = mm_policy.load_conf()
REC = "systemctl start --no-block mia-recorder.service"
BAN = "systemctl start --no-block mia-ban-list.service"


def at(d, hh, mm):
    return datetime(2026, 10, d, hh, mm, tzinfo=IST)


@pytest.mark.parametrize("when,expected", [
    (at(6, 7, 0), [BAN]),            # Tuesday pre-open: ban list only (recorder starts 08:50)
    (at(6, 8, 49), [BAN]),
    (at(6, 8, 50), [REC, BAN]),
    (at(6, 10, 30), [REC, BAN]),     # late launch mid-session
    (at(6, 15, 30), [REC, BAN]),
    (at(6, 15, 31), []),             # after the close
    (at(6, 20, 0), []),
    (at(10, 10, 0), []),             # Saturday
    (at(2, 10, 0), []),              # NSE holiday (2 Oct)
    (at(20, 10, 0), []),             # NSE holiday (20 Oct)
])
def test_launch_plan_live_machine(when, expected):
    assert launch_tasks.plan("launch", when, "live", CONF)[0] == expected


def test_dev_machine_is_a_noop_even_in_session():
    cmds, why = launch_tasks.plan("launch", at(6, 10, 0), "dev", CONF)
    assert cmds == [] and "not the live machine" in why
    assert launch_tasks.plan("preopen", at(6, 8, 35), "dev", CONF)[0] == []


@pytest.mark.parametrize("when,expected", [
    (at(6, 8, 35), ["go-no-go"]), (at(6, 12, 0), ["go-no-go"]), (at(6, 15, 31), []), (at(6, 7, 0), []),
    (at(10, 8, 35), []), (at(20, 8, 35), []),
])
def test_preopen_plan(when, expected):
    assert launch_tasks.plan("preopen", when, "live", CONF)[0] == expected


def test_main_dry_run_starts_nothing(capsys, monkeypatch):
    monkeypatch.setattr(launch_tasks.subprocess, "run", lambda *a, **k: pytest.fail("must not run anything"))
    assert launch_tasks.main(["launch", "--dry-run", "--any-machine", "--now", "2026-10-06T10:00:00+05:30"]) == 0
    out = capsys.readouterr().out
    assert "would run systemctl start --no-block mia-recorder.service" in out and "mia-ban-list.service" in out
    assert launch_tasks.main(["launch", "--now", "2026-10-10T10:00:00+05:30", "--any-machine"]) == 0   # Saturday: no-op
    assert "not an NSE trading day" in capsys.readouterr().out


def test_main_never_fails_when_a_start_fails(monkeypatch, capsys):
    def boom(*a, **k):
        raise OSError("no systemctl")
    monkeypatch.setattr(launch_tasks.subprocess, "run", boom)
    assert launch_tasks.main(["launch", "--any-machine", "--now", "2026-10-06T10:00:00+05:30"]) == 0
    assert "skipped" in capsys.readouterr().out


def _t(rel):
    return (ROOT / rel).read_text(encoding="utf-8")


def test_timers_are_persistent_and_preopen_timer_is_installed():
    assert "Persistent=true" in _t("mia/deploy/systemd/mia-recorder.timer")
    assert "Persistent=true" in _t("mia/deploy/systemd/mia-ban-list.timer")
    timer = _t("deploy/systemd/marketmind-preopen-check.timer")
    assert "OnCalendar=Mon..Fri 08:35 Asia/Kolkata" in timer and "Persistent=true" in timer
    svc = _t("deploy/systemd/marketmind-preopen-check.service")
    assert "launch_tasks.py preopen" in svc and "@SUITE_DIR@" in svc
    suite = _t("scripts/install-suite.sh")
    assert suite.count("marketmind-preopen-check") >= 4
    assert "marketmind-preopen-check.timer" in _t("scripts/post-update.sh")


def test_launcher_runs_checks_without_blocking_and_never_starts_windows_stack():
    ps = _t("scripts/Start-MarketMind.ps1")
    assert "launch_tasks.py" in ps and "marketmind go-no-go" in ps
    block = ps[ps.index("Launch checks"):ps.index("Step 'VS Code")]
    assert "Stop-WithError" not in block and "try {" in block and "catch" in block
    assert not re.search(r"\b(npm|node|uvicorn|Start-Process)\b", block)
    src = _t("scripts/launch_tasks.py")
    assert not re.search(r"place_order|modify_order|cancel_order", src)


def test_tradingday_guard_exit_codes(capsys):
    assert launch_tasks.main(["tradingday", "--now", "2026-10-06T08:55:00+05:30"]) == 0
    assert launch_tasks.main(["tradingday", "--now", "2026-10-20T08:55:00+05:30"]) == 1   # NSE holiday
    assert launch_tasks.main(["tradingday", "--now", "2026-10-10T08:55:00+05:30"]) == 1   # Saturday
    assert "is not an NSE trading day" in capsys.readouterr().out


def test_holiday_gated_timers_have_exec_conditions():
    for rel in ("deploy/systemd/aiad-warm.service.in", "deploy/systemd/aiad-cool.service.in"):
        txt = _t(rel)
        assert "ExecCondition=/usr/bin/python3 @SUITE_DIR@/scripts/launch_tasks.py tradingday" in txt
        assert txt.index("ExecCondition=") < txt.index("ExecStart=")
    # T-594 (D-34): the holiday-gated mia-insight-compare job is retired; its unit must not come back.
    assert not (ROOT / "mia/deploy/systemd/mia-insight-compare.service.in").exists()
    assert not (ROOT / "mia/deploy/systemd/mia-insight-compare.timer").exists()
