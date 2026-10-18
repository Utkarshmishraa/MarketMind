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


def in_live_window(now: datetime | None = None) -> bool:
    from orchestrator.ideas.ban_gate import trading_day
    from orchestrator.ideas.series import IST
    local = (now or datetime.now(IST)).astimezone(IST)
    if not IST_OPEN_GUARD[0] <= local.time() < IST_OPEN_GUARD[1]:
        return False
    answer, _ = trading_day(local.date())
    return answer is not False   # unknown calendar counts as a trading day (fail closed: no heavy job)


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
    if in_live_window():
        print("inside 08:15-15:45 IST on a trading day: not rebuilding now; the nightly backtest_run rebuilds it")
        return 3
    from replay_lab.backtest import cli
    print("rebuilding the backtest gate cache for the new version (replay_lab.backtest.cli run --gate)")
    return cli.main(["run", "--gate"])


if __name__ == "__main__":
    sys.exit(main())
