"""T-224/T-255: the fault-drill harness logic with a fake machine. No real service is touched."""
from __future__ import annotations

import sqlite3
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"
sys.path.insert(0, str(SCRIPTS))
import fault_drill  # noqa: E402
import mm_policy  # noqa: E402

IST = timezone(timedelta(hours=5, minutes=30))
CONF = mm_policy.load_conf()


class FakeMachine(fault_drill.Machine):
    """A unit that becomes healthy `heal_after` simulated seconds after the fault."""

    def __init__(self, heal_after: float, pid_changes: bool = False):
        self.t, self.heal_after, self.fault_at, self.cmds = 0.0, heal_after, None, []
        self.pid, self.pid_changes = 100, pid_changes

    def sh(self, *cmd, timeout=30):
        self.cmds.append(cmd)
        if cmd[:2] == ("systemctl", "kill") or cmd[:2] == ("systemctl", "stop") or cmd[0] == "kill" and cmd[1] == "-STOP":
            self.fault_at = self.t
        if cmd[:2] == ("systemctl", "is-active"):
            return 0, "active"
        return 0, ""

    def healthy(self, unit):
        return self.fault_at is None or (self.t - self.fault_at) >= self.heal_after

    def main_pid(self, unit):
        return 200 if (self.pid_changes and self.healthy(unit) and self.fault_at is not None) else self.pid

    def monotonic(self):
        return self.t

    def sleep(self, seconds):
        self.t += seconds


def test_kill9_passes_inside_budget_and_fails_outside():
    ok = fault_drill.drill_kill9(FakeMachine(heal_after=6), "mia-tracker", CONF)
    assert ok.passed and ok.seconds == 6 and ok.budget == 90
    late = fault_drill.drill_kill9(FakeMachine(heal_after=400), "mia-tracker", CONF)
    assert not late.passed and late.seconds is None and "not healthy" in late.detail


def test_stop_drill_uses_the_watchdog_budget():
    assert fault_drill.drill_stop(FakeMachine(heal_after=70), "mia-athena", CONF).passed
    assert not fault_drill.drill_stop(FakeMachine(heal_after=700), "mia-athena", CONF).passed


def test_freeze_needs_unready_then_a_new_process():
    m = FakeMachine(heal_after=100, pid_changes=True)
    r = fault_drill.drill_freeze(m, "mia-orchestrator", CONF)
    assert r.passed and "readiness failed while frozen" in r.detail
    assert ("kill", "-STOP", "100") in m.cmds
    stuck = fault_drill.drill_freeze(FakeMachine(heal_after=9999, pid_changes=True), "mia-orchestrator", CONF)
    assert not stuck.passed and "not restarted" in stuck.detail


def test_restore_resumes_a_frozen_process_and_restarts_an_unhealthy_unit():
    m = FakeMachine(heal_after=9999)
    m.fault_at = 0.0
    fault_drill.restore(m, "mia-tracker")
    assert ("kill", "-CONT", "100") in m.cmds and ("systemctl", "restart", "mia-tracker") in [c[:3] for c in m.cmds]


def test_db_lock_drill_on_a_copy(tmp_path):
    db = tmp_path / "orch.sqlite3"
    con = sqlite3.connect(db)
    con.execute("create table t(x)"); con.commit(); con.close()
    r = fault_drill.drill_db_lock(db, SCRIPTS.parents[0] / "mia")
    assert r.passed, r.detail
    assert not fault_drill.drill_db_lock(tmp_path / "missing.sqlite3", SCRIPTS.parents[0] / "mia").passed


def test_kite_invalid_mock_makes_go_no_go_say_no_go():
    assert fault_drill.drill_kite_invalid().passed


def test_refusals():
    monday_10 = datetime(2026, 10, 5, 10, 0, tzinfo=IST)
    evening = datetime(2026, 10, 5, 17, 0, tzinfo=IST)
    assert "market hours" in fault_drill.refuse_reason(monday_10, "dev", False)
    assert "live machine" in fault_drill.refuse_reason(evening, "live", False)
    assert fault_drill.refuse_reason(evening, "live", True) is None
    assert fault_drill.refuse_reason(monday_10, "live", True) is not None      # never in market hours on a live machine
    assert fault_drill.refuse_reason(monday_10, "dev", True) is None           # a dev machine may drill with --i-know
    assert fault_drill.refuse_reason(evening, "dev", False) is None


def test_report_and_main_dry_run(tmp_path, monkeypatch, capsys):
    text = fault_drill.report([fault_drill.Result("kill9", "mia-tracker", True, 5.2, 90), fault_drill.Result("stop", "mia-tracker", False, None, 150, "x")],
                              datetime(2026, 10, 5, 17, 0, tzinfo=IST), "dev")
    assert "| PASS | kill9 | mia-tracker | 5.2 | 90 |" in text and "| FAIL | stop |" in text and "FAILURES" in text
    monkeypatch.setattr(mm_policy, "freeze_state", lambda now, *a, **k: {"state": "OPEN", "now": "x"})
    monkeypatch.setattr(mm_policy, "machine_role", lambda **k: "dev")
    assert fault_drill.main(["--dry-run"]) == 0 and "Nothing changed" in capsys.readouterr().out
