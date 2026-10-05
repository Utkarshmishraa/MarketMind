#!/usr/bin/env python3
"""Fault drills (T-224, T-255). Proves the self-healing claims with timings. Report: Markdown, PASS/FAIL per drill.

Run only through scripts/fault-drill.sh. Refuses in market hours (trading day, freeze window) and on a machine whose
role is live unless --i-know. The logic is separated from the machine (class Machine) so it is unit-tested with a
fake; nothing here runs in the release gate against real services.

Drills (per required unit unless noted):
  kill9    systemctl kill -s SIGKILL   -> unit active AND healthy again within DRILL_RESTART_BUDGET_SECONDS (systemd)
  stop     systemctl stop              -> restored by the watchdog within DRILL_WATCHDOG_BUDGET_SECONDS
  freeze   SIGSTOP the main process    -> readiness fails, watchdog restarts it within DRILL_FREEZE_RESTART_BUDGET_SECONDS
  db-lock  (COPY of the Orchestrator DB, write-locked by a second connection) -> Repository.writable() reports False
  kite     (mock, no service touched)  -> the morning go/no-go turns NO-GO when the Kite session is invalid
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mm_policy  # noqa: E402

REQUIRED = {  # unit -> health URL (the watchdog's own list for the platform's required services)
    "mia-athena": "http://127.0.0.1:8000/health",
    "mia-orchestrator": "http://127.0.0.1:8001/health",
    "mia-tracker": "http://127.0.0.1:8002/api/tracker/status",
    "mia-insight-data": "http://127.0.0.1:8004/health",
}


@dataclass
class Result:
    drill: str
    target: str
    passed: bool
    seconds: float | None
    budget: float | None
    detail: str = ""


class Machine:
    """Everything that touches the system; tests replace it."""

    def sh(self, *cmd: str, timeout: int = 30) -> tuple[int, str]:
        try:
            out = subprocess.run(list(cmd), capture_output=True, text=True, timeout=timeout)
            return out.returncode, (out.stdout + out.stderr).strip()
        except (OSError, subprocess.TimeoutExpired) as exc:
            return 1, str(exc)

    def healthy(self, unit: str) -> bool:
        if self.sh("systemctl", "is-active", unit)[1].strip() != "active":
            return False
        try:
            with urllib.request.urlopen(REQUIRED[unit], timeout=5) as r:
                body = r.read(200000)
                if r.status != 200:
                    return False
                try:
                    data = json.loads(body)
                    return not (isinstance(data, dict) and data.get("ready") is False)
                except ValueError:
                    return True
        except Exception:  # noqa: BLE001
            return False

    def main_pid(self, unit: str) -> int:
        try:
            return int(self.sh("systemctl", "show", unit, "-p", "MainPID", "--value")[1] or 0)
        except ValueError:
            return 0

    def monotonic(self) -> float:
        return time.monotonic()

    def sleep(self, seconds: float) -> None:
        time.sleep(seconds)


def wait_until(machine: Machine, predicate, budget: float, poll: float = 1.0) -> float | None:
    """Seconds until predicate() is true, or None when the budget runs out."""
    start = machine.monotonic()
    while True:
        elapsed = machine.monotonic() - start
        if predicate():
            return elapsed
        if elapsed >= budget:
            return None
        machine.sleep(poll)


def restore(machine: Machine, unit: str) -> None:
    pid = machine.main_pid(unit)
    if pid:
        machine.sh("kill", "-CONT", str(pid))
    if not machine.healthy(unit):
        machine.sh("systemctl", "reset-failed", unit)
        machine.sh("systemctl", "restart", unit, timeout=60)


def drill_kill9(machine, unit, conf):
    budget = float(conf["DRILL_RESTART_BUDGET_SECONDS"])
    machine.sh("systemctl", "kill", "-s", "SIGKILL", unit)
    took = wait_until(machine, lambda: machine.healthy(unit), budget)
    return Result("kill9", unit, took is not None, took, budget, "restarted by systemd" if took is not None else "not healthy within budget")


def drill_stop(machine, unit, conf):
    budget = float(conf.get("DRILL_WATCHDOG_BUDGET_SECONDS", 150))
    machine.sh("systemctl", "stop", unit, timeout=60)
    took = wait_until(machine, lambda: machine.healthy(unit), budget, poll=2.0)
    return Result("stop", unit, took is not None, took, budget, "restored by the watchdog" if took is not None else "watchdog did not restore it")


def drill_freeze(machine, unit, conf):
    budget = float(conf["DRILL_FREEZE_RESTART_BUDGET_SECONDS"])
    pid = machine.main_pid(unit)
    if not pid:
        return Result("freeze", unit, False, None, budget, "no main pid")
    machine.sh("kill", "-STOP", str(pid))
    machine.sleep(2)
    was_unready = not machine.healthy(unit)
    # A restarted unit has a different pid; the frozen one is gone.
    took = wait_until(machine, lambda: machine.main_pid(unit) not in (0, pid) and machine.healthy(unit), budget, poll=5.0)
    ok = took is not None and was_unready
    return Result("freeze", unit, ok, took, budget,
                  ("readiness failed while frozen; " if was_unready else "WARNING: still looked ready while frozen; ") +
                  ("restarted by the watchdog" if took is not None else "not restarted within budget"))


def drill_db_lock(db_copy_source: Path | None, mia_dir: Path) -> Result:
    """On a COPY: hold a write lock from a second connection, then the Orchestrator's readiness probe must say no."""
    start = time.monotonic()
    if db_copy_source is None or not db_copy_source.exists():
        return Result("db-lock", "orchestrator DB (copy)", False, None, None, "no Orchestrator database to copy")
    tmp = Path(tempfile.mkdtemp(prefix="mm-drill-"))
    try:
        copy = tmp / "copy.sqlite3"
        shutil.copy2(db_copy_source, copy)
        sys.path.insert(0, str(mia_dir))
        from orchestrator.storage import Repository
        holder = sqlite3.connect(copy, timeout=1, isolation_level=None)
        holder.execute("BEGIN EXCLUSIVE")
        try:
            ok, error = Repository(copy).writable(timeout=0.5)
        finally:
            holder.execute("ROLLBACK"); holder.close()
        ok_after, _ = Repository(copy).writable(timeout=1.0)
        passed = (ok is False) and ok_after is True
        return Result("db-lock", "orchestrator DB (copy)", passed, time.monotonic() - start, None,
                      f"locked -> writable={ok} ({error}); released -> writable={ok_after}")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def drill_kite_invalid() -> Result:
    """Mock: the Athena Kite status says the token is invalid; the morning go/no-go must say NO-GO. No service touched."""
    import go_no_go

    class Mock(go_no_go.Env):
        def http(self, url, timeout=8):
            if "kite/status" in url:
                return 200, {"tokenValid": False, "hasAccessToken": True}
            return 0, None
        def git(self, *a): return None
        def disk_free_gb(self, p): return 500.0
        def http_date(self, u, timeout=8): return None
        def bundle_status(self, d): return None
    results = go_no_go.run_checks(Mock(), mm_policy.load_conf())
    kite = next((r for r in results if r.name == "Kite session"), None)
    ok = kite is not None and kite.status == go_no_go.FAIL
    return Result("kite-invalid", "go/no-go (mock)", ok, None, None, f"Kite session check -> {kite.status if kite else 'missing'}")


def refuse_reason(now: datetime, role: str, i_know: bool) -> str | None:
    state = mm_policy.freeze_state(now)
    if state["state"] == "FROZEN" and not i_know:
        return f"market hours ({state['now']}): fault drills would hurt a live session"
    if role == "live" and not i_know:
        return "this is a live machine"
    if i_know and state["state"] == "FROZEN" and role == "live":
        return "market hours on a live machine: --i-know does not override this combination"
    return None


def report(results: list[Result], when: datetime, role: str) -> str:
    lines = [f"# Fault drill report - {when.strftime('%Y-%m-%d %H:%M')} - role {role}", "",
             f"**{'ALL PASS' if all(r.passed for r in results) else 'FAILURES'}** ({sum(r.passed for r in results)}/{len(results)})", "",
             "| Result | Drill | Target | Seconds | Budget | Detail |", "|---|---|---|---|---|---|"]
    for r in results:
        lines.append(f"| {'PASS' if r.passed else 'FAIL'} | {r.drill} | {r.target} | "
                     f"{'' if r.seconds is None else f'{r.seconds:.1f}'} | {'' if r.budget is None else f'{r.budget:.0f}'} | {r.detail} |")
    return "\n".join(lines) + "\n"


def run_all(machine: Machine, conf: dict, units: list[str], which: set[str], db_source: Path | None, mia_dir: Path) -> list[Result]:
    results: list[Result] = []
    for name, fn in (("kill9", drill_kill9), ("stop", drill_stop), ("freeze", drill_freeze)):
        if name not in which:
            continue
        for unit in units:
            try:
                results.append(fn(machine, unit, conf))
            finally:
                restore(machine, unit)
    if "db-lock" in which:
        results.append(drill_db_lock(db_source, mia_dir))
    if "kite" in which:
        results.append(drill_kite_invalid())
    return results


def main(argv: list[str] | None = None, machine: Machine | None = None) -> int:
    ap = argparse.ArgumentParser(prog="fault-drill")
    ap.add_argument("--i-know", action="store_true", help="allow running on a live machine (never in market hours)")
    ap.add_argument("--only", default="kill9,stop,freeze,db-lock,kite")
    ap.add_argument("--units", default=",".join(REQUIRED))
    ap.add_argument("--report-dir", default="/var/log/marketmind/drills")
    ap.add_argument("--dry-run", action="store_true", help="show what would run, change nothing")
    a = ap.parse_args(argv)
    conf = mm_policy.load_conf()
    role = mm_policy.machine_role(conf=conf)
    now = datetime.now().astimezone()
    why = refuse_reason(now, role, a.i_know)
    if why:
        print(f"REFUSED: {why}. Re-run after 15:45 on a dev machine, or with --i-know outside market hours.")
        return 3
    which, units = set(a.only.split(",")), [u for u in a.units.split(",") if u in REQUIRED]
    if a.dry_run:
        print(f"Would run {sorted(which)} on {units} (role {role}). Nothing changed.")
        return 0
    machine = machine or Machine()
    db = Path(os.environ.get("ORCHESTRATOR_DB_PATH", mm_policy.ROOT / "mia" / "orchestrator" / "data" / "orchestrator.sqlite3"))
    results = run_all(machine, conf, units, which, db, mm_policy.ROOT / "mia")
    text = report(results, now, role)
    print(text)
    try:
        out = Path(a.report_dir); out.mkdir(parents=True, exist_ok=True)
        (out / f"drill-{now.strftime('%Y%m%d-%H%M%S')}.md").write_text(text, encoding="utf-8")
    except OSError:
        pass
    return 0 if all(r.passed for r in results) else 1


if __name__ == "__main__":
    sys.exit(main())
