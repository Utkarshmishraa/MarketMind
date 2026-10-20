"""T-1063 (found live 19 Oct: a deploy changed the gate config version and the Backtest page stayed empty until the next
trading night): is the backtest cache built for the version this code computes, and if not, rebuild it now when the
market is closed.

    python -m replay_lab.backtest.stale_check            report: CURRENT / STALE (exit 0 / 3)
    python -m replay_lab.backtest.stale_check --rebuild  STALE and outside the live window: run the gate rebuild

The deploy (deploy/docker/Run-Docker.ps1 -Action up) runs it detached in the scheduler container after every deploy.
Inside the live window it never starts the CPU-heavy rebuild (T-374: hours of CPU beside the live stack); the nightly
backtest_run then rebuilds it. Read-only apart from the rebuild itself; no Kite calls, no orders.
"""
from __future__ import annotations

import argparse
import sys
from datetime import datetime, time

IST_OPEN_GUARD = (time(8, 15), time(15, 45))   # the change-freeze window (docs/PROCESS.md): no heavy jobs inside it


def status() -> dict:
    from replay_lab.backtest import data_root, gate_store, load_config
    bt = load_config()
    root = data_root(bt)
    path = gate_store.store_path(root, bt) if root is not None else None
    version = gate_store.gate_config_version()
    if path is None or not path.is_file():
        return {"state": "STALE", "version": version, "built_for": None, "reason": "no backtest cache yet"}
    run = gate_store.GateStore(path, read_only=True).latest_run("COMPLETE") or {}
    built = run.get("config_version")
    return {"state": "CURRENT" if built == version else "STALE", "version": version, "built_for": built,
            "finished_at": run.get("finished_at"),
            "reason": "" if built == version else f"latest complete run is for version {built}, this code computes {version}"}


def rebuild_running(now: datetime | None = None, max_hours: float = 3.0) -> bool:
    """A run of the gate cache started within ``max_hours`` and not finished (a deploy during a rebuild must not start
    a second one; an older unfinished run is a crashed one and does not block)."""
    from datetime import timezone
    from replay_lab.backtest import data_root, gate_store, load_config
    bt = load_config()
    root = data_root(bt)
    path = gate_store.store_path(root, bt) if root is not None else None
    if path is None or not path.is_file():
        return False
    run = gate_store.GateStore(path, read_only=True).latest_run(None) or {}
    if run.get("finished_at") or not run.get("started_at"):
        return False
    started = datetime.fromisoformat(str(run["started_at"]).replace("Z", "+00:00"))
    age = ((now or datetime.now(timezone.utc)) - started).total_seconds() / 3600
    return age < max_hours


def in_live_window(now: datetime | None = None) -> bool:
    from orchestrator.ideas.ban_gate import trading_day
    from orchestrator.ideas.series import IST
    local = (now or datetime.now(IST)).astimezone(IST)
    if not IST_OPEN_GUARD[0] <= local.time() < IST_OPEN_GUARD[1]:
        return False
    answer, _ = trading_day(local.date())
    return answer is not False   # unknown calendar counts as a trading day (fail closed: no heavy job)


def seconds_until_live_window(now: datetime | None = None) -> float | None:
    """Seconds until today's 08:15 IST guard starts on a trading day, or None (later today, or not a trading day)."""
    from orchestrator.ideas.ban_gate import trading_day
    from orchestrator.ideas.series import IST
    local = (now or datetime.now(IST)).astimezone(IST)
    start = local.replace(hour=IST_OPEN_GUARD[0].hour, minute=IST_OPEN_GUARD[0].minute, second=0, microsecond=0)
    if local >= start:
        return None
    answer, _ = trading_day(local.date())
    return None if answer is False else (start - local).total_seconds()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--rebuild", action="store_true", help="rebuild the gate cache when stale and the market is closed")
    args = parser.parse_args(argv)
    s = status()
    print(f"backtest cache {s['state']}: {s['reason'] or 'built for ' + s['version']}")
    if s["state"] == "CURRENT":
        return 0
    if not args.rebuild:
        return 3
    if rebuild_running():
        print("a backtest rebuild is already running: not starting a second one")
        return 0
    if in_live_window():
        print("inside 08:15-15:45 IST on a trading day: not rebuilding now; the nightly backtest_run rebuilds it")
        return 3
    stop_at = seconds_until_live_window()
    if stop_at is not None:   # owner 20 Oct (jobs load): a rebuild started before the open never runs into the session
        import os
        import signal
        import threading
        try:
            os.setpgrp()   # its own process group (this rebuild + the workers it starts), never the scheduler's
        except OSError:
            pass

        def _stop() -> None:
            print("the live window opens: rebuild stopped; the nightly backtest_run finishes it", flush=True)
            os.killpg(os.getpgrp(), signal.SIGTERM)   # this rebuild and its worker processes only
        threading.Timer(stop_at, _stop).start()
    from replay_lab.backtest import cli
    print("rebuilding the backtest gate cache for the new version (replay_lab.backtest.cli run --gate)")
    return cli.main(["run", "--gate"])


if __name__ == "__main__":
    sys.exit(main())
