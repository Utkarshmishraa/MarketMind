"""The after-close chain's backtest step when another backtest run holds the run lock (live 29 Oct: no night rest).

A deploy's stale-cache rebuild (stale_check --rebuild, 17:12-18:48 IST) held <data root>/.backtest-run.lock; the
chain's backtest_run refused at once (cli.single_run_lock, exit 1), used its retries inside the rebuild's 96 minutes
and ended FAILED, so the night rest (deploy/docker/rest_cycle.py, critical job not SUCCESS) held the stack up all
night although the rebuild had written results current through the session.

    python -m backtest.core.run_wait --session YYYY-MM-DD [--wait-minutes N] [cli run arguments, e.g. --gate]

When the lock is free it runs ``cli run`` as before. When it is held it waits for the holder (polling the lock, at
most the chain's wait budget, batches.yaml settings.chain_wait_max_minutes), then:

- the results are CURRENT for the session (the newest complete gate run is built for the version this code computes
  and its own data coverage record holds the session in every layer): exit 0, "already current,
  built by <that run>", nothing replayed;
- otherwise (older data, another version, no coverage record: never counted as done) it runs ``cli run`` itself;
- the budget runs out with the lock still held: exit 1 (cli's lock-busy exit, TRANSIENT), the scheduler retries;
- owner 10 Nov 2026 (9 Nov: backtest_run FAILED while a deploy's rebuild still ran after 60 min): while the holder is a
  stale-cache rebuild that is still advancing (its progress file RUNNING and updated, stale_check.rebuild_progress), the
  wait JOINS it past the budget, up to JOIN_MAX_SECONDS in all, and then decides as above.

Its own module, outside the backtest fingerprint (gate_store.CLOSURE_ROOTS: it only decides whether to run; no cell
or certification depends on it). No Kite call, no order.
"""
from __future__ import annotations

import argparse
import sys
import time as clock
from datetime import date, datetime
from pathlib import Path
from typing import Callable

EXIT_LOCK_BUSY = 1        # cli run's lock-busy exit: TRANSIENT (jobs.retry_policy), retried after back-off
POLL_SECONDS = 30.0       # one check of the lock file every 30 s (a rebuild takes minutes to hours)
# the longest a chain step waits in all while a rebuild advances: backtest_run's timeout (batches.yaml, 7200 s) less the
# time to replay after it if its results are still not current (measured 26 Oct: a full gate run ~25 min). UNCALIBRATED.
JOIN_MAX_SECONDS = 90 * 60.0


def rebuild_advancing(root: Path) -> bool:
    """A stale-cache rebuild holds the lock and is still writing its progress (not stalled or killed)."""
    try:
        from backtest.core.stale_check import rebuild_progress
        progress = rebuild_progress(root)
    except Exception:  # noqa: BLE001 - unknown progress: do not join (the budget rule stands)
        return False
    return bool(progress and progress.get("state") == "RUNNING")


def lock_free(root: Path) -> bool:
    """No run holds the run lock now (probed: taken and released at once)."""
    return wait_until_free(root, 0.0) is not None


def budget_seconds() -> float:
    """The chain's wait budget (config/batches.yaml settings.chain_wait_max_minutes) in seconds; 0 when the scheduler
    config is unreadable (no wait: the lock-busy exit at once, as before)."""
    try:
        from jobs.jobs import load_settings
        return float(load_settings().chain_wait_max_minutes) * 60.0
    except Exception:  # noqa: BLE001 - unreadable config: never wait on an unknown budget
        return 0.0


def holder_line(root: Path) -> str:
    """Plain words for the run that holds the lock: a stale-cache rebuild with its progress, else 'another run'."""
    try:
        from backtest.core.stale_check import rebuild_progress
        progress = rebuild_progress(root)
    except Exception:  # noqa: BLE001 - progress is advice only
        progress = None
    if progress and progress.get("state") == "RUNNING":
        done = [f"{p['done']}/{p['total']}" for p in (progress.get("fo"), progress.get("equity")) if isinstance(p, dict)]
        return (f"a stale-cache rebuild started {progress.get('started_at')}"
                + (f" ({', '.join(done)} symbols)" if done else ""))
    return "another backtest run (a deploy's stale-cache rebuild or a manual run)"


def rebuild_in_progress(root: Path) -> bool:
    """T-3239: a stale-cache rebuild holds the rebuild lock (stale_check.REBUILD_LOCK) for its whole ``--rebuild``, also
    in the moments it does not hold the run lock (recovering an interrupted rebuild, probing, starting its replay)."""
    from backtest.core.stale_check import rebuild_lock_holder
    return rebuild_lock_holder(root) is not None


def _free(root: Path, also_busy: Callable[[], bool] | None) -> bool:
    from backtest.core.cli import single_run_lock
    handle = single_run_lock(root)
    if handle is None:
        return False
    handle.close()
    return also_busy is None or not also_busy()


def wait_until_free(root: Path, budget: float, *, now: Callable[[], float] = clock.monotonic,
                    wait: Callable[[float], None] = clock.sleep, poll: float = POLL_SECONDS,
                    join: Callable[[], bool] | None = None, join_max: float = 0.0,
                    also_busy: Callable[[], bool] | None = None) -> float | None:
    """Seconds waited until no other run holds the lock (exactly 0.0: free at the first probe, nothing waited), or None
    when it is still held after ``budget`` seconds, or, while ``join()`` says the holder still advances, after
    ``join_max`` seconds in all. The lock is probed (taken and released at once); ``also_busy()`` names another holder
    counted as busy (T-3239: a rebuild holding the rebuild lock); ``now`` / ``wait`` / ``join`` are injected in tests."""
    start = now()
    free = _free(root, also_busy)
    if free:
        return 0.0            # T-3239: 8 Nov logged "waited 0 min ... running now" for a lock that was free at once
    while not free:           # bounded by ``budget`` (or ``join_max``): a wait inside one chain step
        spent = now() - start
        joined = join is not None and spent >= budget and join()
        left = (max(budget, join_max) if joined else budget) - spent
        if left <= 0:
            return None
        wait(min(poll, left))
        free = _free(root, also_busy)
    return max(now() - start, 0.0)


def current_for(root: Path, config: dict, session: date | None) -> tuple[bool, str, dict]:
    """(current, plain reason, newest complete gate run). Fail closed: no cache, another version, or (with a session)
    no data coverage record written by that run (backtest.core.coverage, source gate_run, written after the run
    started) or a record whose data does not hold the session in every layer is not current. A replay of the same data
    gives the same results, so a run whose own data holds the session is what this chain step would produce."""
    from backtest.core import coverage, gate_store
    path = gate_store.store_path(root, config)
    if not path.is_file():
        return False, "no backtest cache yet", {}
    run = gate_store.GateStore(path, read_only=True).latest_run("COMPLETE") or {}
    if not run:
        return False, "no complete backtest run in the cache", {}
    version = gate_store.current_version()
    if run.get("config_version") != version:
        return False, f"the newest complete run is for version {run.get('config_version')}, not {version}", run
    if session is None:
        return True, f"built for version {version}", run
    record = coverage.read(coverage.path(root, config))
    if not _written_by(record, run):
        return False, "the newest complete run left no record of which session its data holds", run
    day = session.isoformat()
    behind = sorted(name for name, layer in (record.get("layers") or {}).items()
                    if not layer.get("as_of_session") or layer["as_of_session"] < day)
    if not record.get("as_of_session") or record["as_of_session"] < day or behind:
        return False, (f"its data holds only to {record.get('as_of_session')}"
                       + (f" ({', '.join(behind)} behind)" if behind else "") + f", not {day}"), run
    return True, f"its data holds {day} in every layer", run


def _written_by(record: dict | None, run: dict) -> bool:
    """The coverage record was written by ``run`` (a gate run's record, written after that run started)."""
    from backtest.core.coverage import SOURCE_GATE_RUN
    if not record or record.get("source") != SOURCE_GATE_RUN or not run.get("started_at"):
        return False
    try:
        written = datetime.fromisoformat(str(record.get("written_at")).replace("Z", "+00:00"))
        started = datetime.fromisoformat(str(run["started_at"]).replace("Z", "+00:00"))
    except ValueError:
        return False
    return written >= started


def built_by(run: dict) -> str:
    return (f"run {run.get('run_id')} (started {run.get('started_at')}, finished {run.get('finished_at')}, "
            f"{run.get('cells')} cells)")


def run(cli_args: list[str], session: date | None, budget: float, *, root: Path | None = None,
        config: dict | None = None, now: Callable[[], float] = clock.monotonic,
        wait: Callable[[float], None] = clock.sleep, main: Callable[[list[str]], int] | None = None,
        rebuild_owned: bool = False) -> int:
    """Run ``cli run`` once no other backtest run is in progress (single flight, T-3239). ``rebuild_owned``: the caller is
    the stale-cache rebuild holding the rebuild lock itself, so only the run lock counts; every other caller also waits
    for (joins) a rebuild that holds the rebuild lock, and never starts a replay beside it.

    T-3255: one SIGTERM / SIGHUP anywhere in it (the lock wait, the single-worker replay of the after-close job, the
    cache writes; the worker pool has its own handler inside) stops it with one line and exit 128 + the signal. Before,
    only the pool's window handled it, elsewhere the default action killed the process with no word in the log."""
    from backtest.core.incremental import RunStopped, stop_on_term
    try:
        with stop_on_term():
            return _single_flight(cli_args, session, budget, root=root, config=config, now=now, wait=wait, main=main,
                                  rebuild_owned=rebuild_owned)
    except RunStopped as stopped:
        print(f"backtest run stopped by signal {stopped.signum}: no worker is left running and no new one starts; "
              "the run lock goes with this process and the finished units stay in the run checkpoint",
              file=sys.stderr, flush=True)
        raise


def _single_flight(cli_args: list[str], session: date | None, budget: float, *, root: Path | None,
                   config: dict | None, now: Callable[[], float], wait: Callable[[float], None],
                   main: Callable[[list[str]], int] | None, rebuild_owned: bool) -> int:
    from backtest.core import cli, data_root, load_config
    config = config if config is not None else load_config()
    root = root if root is not None else data_root(config)
    main = main or cli.main
    if root is None:
        return main(cli_args)                       # cli reports "no replay data root found" (exit 2)
    holder = holder_line(root)
    also_busy = None if rebuild_owned else (lambda: rebuild_in_progress(root))
    if not _free(root, also_busy):
        print(f"backtest run in progress ({holder}): joining it, not starting a second one", flush=True)
    waited = wait_until_free(root, budget, now=now, wait=wait, join=lambda: rebuild_advancing(root),
                             join_max=JOIN_MAX_SECONDS, also_busy=also_busy)
    if waited is None:
        print(f"backtest run not started: {holder_line(root)} still holds {Path(root) / '.backtest-run.lock'} after "
              f"{budget / 60:.0f} min (the chain's wait budget; a rebuild that kept advancing was joined up to "
              f"{JOIN_MAX_SECONDS / 60:.0f} min); it writes the same cache, the scheduler tries again",
              file=sys.stderr, flush=True)
        return EXIT_LOCK_BUSY
    if waited > 0:
        current, why, newest = current_for(root, config, session)
        if current:
            line = f"backtest results already current, built by {built_by(newest)} that held the run lock: {why}"
            print(line, flush=True)
            from shared.contracts.batch_result import report
            report(0, int(newest.get("cells") or 0), None, detail=line, already_current=True)
            return 0
        print(f"waited {waited / 60:.1f} min for {holder}; results not current ({why}): running now", flush=True)
    return main(cli_args)


def skip_version_recompute() -> bool:
    """Owner 19 Nov 2026 ("the backtest rebuild must not trigger after each deploy"): the nightly step with
    batches.yaml loop.stale_rebuild.on_deploy false and results that exist for an OLDER build does nothing: a version
    change means every changed family's replay is recomputed (the heavy rebuild), and the switch says a version change
    starts none by itself. One plain line, the batch result (nothing expected), True. No cache at all, results for this
    build, or the switch on: False (the run goes on as before). Never raises: an unreadable status runs as before."""
    try:
        from backtest.core import stale_check
        s = stale_check.status()
        if s["state"] != "STALE" or s.get("built_for") is None or stale_check.rebuild_on_deploy():
            return False
        line = stale_check.skip_line(s["built_for"], s["version"])
    except Exception:  # noqa: BLE001 - unknown state: the run goes on as before, never a silent skip
        return False
    print(line, flush=True)
    from shared.contracts.batch_result import report
    report(0, 0, 0, detail=line, version_mismatch_skipped=True)
    return True


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--session", help="the batch session (YYYY-MM-DD) the results must be current through")
    parser.add_argument("--wait-minutes", type=float, default=None,
                        help="wait at most this long for another run's lock (default: the chain's wait budget)")
    parser.add_argument("--force", action="store_true",
                        help="owner 19 Nov 2026: replay although the results are for an older build and "
                             "batches.yaml loop.stale_rebuild.on_deploy is false")
    args, rest = parser.parse_known_args(argv)
    if not args.force and skip_version_recompute():
        return 0
    budget = args.wait_minutes * 60.0 if args.wait_minutes is not None else budget_seconds()
    session = date.fromisoformat(args.session) if args.session else None
    return run(["run", *rest], session, budget)


if __name__ == "__main__":
    sys.exit(main())
