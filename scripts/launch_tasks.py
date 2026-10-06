#!/usr/bin/env python3
"""R-095 P0: things that must happen when MarketMind is launched or when 08:35 IST arrives, on the live machine only.

  launch_tasks.py launch    start the recorder (08:50-15:30 IST) and the F&O ban-list fetch (before 15:30) on a
                            trading day, because their timers do not replay a missed slot to a late launch
  launch_tasks.py preopen   run the read-only morning go/no-go (logged under /var/log/marketmind/verify)
  launch_tasks.py tradingday  systemd ExecCondition guard: exit 0 on an NSE trading day, 1 (unit skipped, not failed)
                            on a weekend/holiday; any machine, no side effects (aiad warm/cool timers)

Everything is a no-op (exit 0, one line saying why) when this is not the live machine, the day is not an NSE trading
day or the time is outside the window. Only existing, idempotent systemd units are started (--no-block); never an
order, never Kite, never the Windows stack. `--dry-run` prints what would happen, `--now ISO` / `--any-machine` are for tests.
"""
from __future__ import annotations

import argparse
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mm_policy  # noqa: E402

IST = ZoneInfo("Asia/Kolkata")
# T-360: intentionally fixed OPERATIONS windows (when a late launch still starts a unit), not exchange timings: the
# recorder stops itself at 15:35 and new alerts end at 15:15, so these do not follow config/session_schedule.yaml.
RECORDER_FROM, RECORDER_TO = "08:50", "15:30"
BAN_LIST_TO = "15:30"
PREOPEN_FROM, PREOPEN_TO = "08:30", "15:30"


def in_window(now: datetime, start: str, end: str) -> bool:
    t = now.astimezone(IST).time().replace(second=0, microsecond=0)
    return mm_policy.hm(start) <= t <= mm_policy.hm(end)


def plan(task: str, now: datetime, role: str, conf: dict[str, str], any_machine: bool = False) -> tuple[list[str], str]:
    """Return (commands, reason). Empty commands means nothing to do and the reason says why."""
    now = now.astimezone(IST)
    if role != "live" and not any_machine:
        return [], f"not the live machine (role {role})"
    if not mm_policy.is_trading_day(now.date(), conf):
        return [], f"{now.date()} is not an NSE trading day"
    if task == "launch":
        cmds = []
        if in_window(now, RECORDER_FROM, RECORDER_TO):
            cmds.append("systemctl start --no-block mia-recorder.service")
        if now.time() <= mm_policy.hm(BAN_LIST_TO):
            cmds.append("systemctl start --no-block mia-ban-list.service")
        return cmds, "" if cmds else f"outside the session windows ({now:%H:%M} IST)"
    if task == "preopen":
        if not in_window(now, PREOPEN_FROM, PREOPEN_TO):
            return [], f"outside {PREOPEN_FROM}-{PREOPEN_TO} IST ({now:%H:%M})"
        return ["go-no-go"], ""
    return [], f"unknown task {task}"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="launch_tasks")
    ap.add_argument("task", choices=["launch", "preopen", "tradingday"])
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--any-machine", action="store_true")
    ap.add_argument("--now")
    a = ap.parse_args(argv)
    conf = mm_policy.load_conf()
    now = datetime.fromisoformat(a.now) if a.now else datetime.now(IST)
    if now.tzinfo is None:
        now = now.replace(tzinfo=IST)
    if a.task == "tradingday":
        ok = mm_policy.is_trading_day(now.astimezone(IST).date(), conf)
        print(f"launch tasks (tradingday): {now.astimezone(IST).date()} {'is' if ok else 'is not'} an NSE trading day")
        return 0 if ok else 1
    cmds, why = plan(a.task, now, mm_policy.machine_role(conf=conf), conf, a.any_machine)
    if not cmds:
        print(f"launch tasks ({a.task}): nothing to do - {why}")
        return 0
    for cmd in cmds:
        print(f"launch tasks ({a.task}): {'would run' if a.dry_run else 'running'} {cmd}")
        if a.dry_run:
            continue
        try:
            if cmd == "go-no-go":
                # Read-only; its own exit code (1 = NO-GO) is the verdict, never a failure of this wrapper.
                subprocess.run([sys.executable, str(Path(__file__).resolve().parent / "go_no_go.py")], timeout=300, check=False)
            else:
                r = subprocess.run(cmd.split(), timeout=30, capture_output=True, text=True, check=False)
                if r.returncode != 0:
                    print(f"  could not start ({r.returncode}): {(r.stderr or r.stdout).strip()[:200]}")
        except (OSError, subprocess.SubprocessError) as exc:
            print(f"  skipped: {exc}")
    return 0   # never blocks a launch or fails a unit


if __name__ == "__main__":
    sys.exit(main())
