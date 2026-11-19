"""Backtest evidence CLI (T-190). Read-only Kite use; nothing here places orders or approves trades.

    python -m backtest.core.cli fetch [--symbols RELIANCE NIFTY] [--only day 5minute minute options futures_continuous] [--plan]
                                      [--from YYYY-MM-DD]
    python -m backtest.core.cli run [--symbols ...] [--intervals 5minute minute]
                                          [--layers REAL_OPTION MODELLED EQUITY] [--gate [--as-of YYYY-MM-DD]]
                                          [--workers N] [--full] [--no-store]   (T-971: parallel, incremental)
    python -m backtest.core.cli report [--symbol RELIANCE]
    python -m backtest.core.cli lookup RELIANCE STAGED_BREAKOUT CE

`fetch --plan` prints requests, Kite time and disk for the configured history without any request or credential,
and the backfill progress (percent of symbol series complete, nights remaining at the per-night budget).
`fetch --budget-minutes N` caps one night's run (the nightly batch passes less than its job timeout, so the run stops
itself cleanly, resumable, instead of being killed): the multi-night T-225 backfill can then never starve the jobs
that label the evening's session, which run before it.
`run --gate` also writes the T-225 regime-matched cell cache (gate.sqlite3); it does not gate anything (Batch 2).

`fetch --from YYYY-MM-DD` asks every chosen interval from that session instead of its configured days back (T-3225
follow-up: `fetch --symbols "NIFTY 50" --only minute --from 2020-01-01` fills the 1-minute store the research tools
read, data/backtest/minute/NIFTY_50/); only the sessions the store has not asked are requested, so it is resumable.
A fetch refuses, and a running one stops resumable, in the change freeze (shared.session) and the fetch blackout.
`fetch --session YYYY-MM-DD` (the nightly batch passes its session) records that session as missed when the run stops
for a dead Kite login or a down market-data (T-1739), in <data root>/backtest/fetch_progress.json "missed".
Every fetch records coverage only up to bar finality (data.coverage_end, T-1740); the day bars of the --session
session only to its open (T-2073: provisional, so the next night's chain re-reads them and a late close correction
replaces the evening's bar).

Exit codes: 0 done (a fetch stopped by the blackout / runtime cap is resumable and still 0), 1 error (also: market-data
not reachable or not serving history, the run stopped at once; its last stderr line names the error), 2 no data root,
77 Kite login not valid (the first login answer stops the run: backtest.kite_session.EXIT_KITE_SESSION).
"""
from __future__ import annotations

import argparse
import asyncio
import json
import math
import sys
import time as clock
from pathlib import Path

# T-3805: the money formatter moved with the report text to run_report (not fingerprinted); this import keeps the
# fingerprint's file list (gate_store.IMPLEMENTATION_FILES names shared/contracts/money.py) as it is until the lead drops it
from shared.contracts.money import rupees  # noqa: F401
from backtest.core import data_root, input_guard, load_config, run_report   # T-3805: what a run prints (report only)
# P0 data consistency (18 Nov 2026): why the last replay published nothing (its inputs changed while it ran)
INVALIDATED_FILE = "backtest/run_invalidated.json"


def backfill_progress(plan_result: dict, budget_minutes: float) -> dict:
    """Percent of symbol series complete and nights left at ``budget_minutes`` of Kite time per night (options excluded:
    their request count is a per-run cap, not a backlog)."""
    rows = [r for r in plan_result["rows"] if r["kind"] != "options" and r.get("symbols")]
    total = sum(r["symbols"] for r in rows)
    complete = sum(r.get("already_complete") or 0 for r in rows)   # futures_continuous rows carry None
    rate = float(plan_result["rate_limit_per_second"])
    # T-3806 review: the backfill lane's series count in the total; its requests run on its own budget each night
    lane_requests = sum(r["requests"] for r in rows if r.get("lane"))
    requests = sum(r["requests"] for r in rows if not r.get("lane"))
    per_night = max(1.0, budget_minutes * 60 * rate)
    nights = math.ceil(requests / per_night) if requests else 0
    lane_budget = plan_result.get("backfill_budget_minutes")
    lane_nights = math.ceil(lane_requests / max(1.0, lane_budget * 60 * rate)) if lane_requests and lane_budget else 0
    percent = round(100.0 * complete / total, 1) if total else 100.0
    line = (f"backfill {percent:g}% of {total} series complete, {requests:,} requests left, "
            f"{nights} night(s) remaining at {budget_minutes:g} min/night")
    if lane_budget is not None:
        line += (f"; backfill lane {lane_requests:,} requests left, {lane_nights} night(s) at its "
                 f"{lane_budget:g} min/night")
    return {"series_total": total, "series_complete": complete, "percent_complete": percent,
            "requests_remaining": requests, "nights_remaining": nights, "budget_minutes": budget_minutes,
            "lane_requests_remaining": lane_requests, "lane_nights_remaining": lane_nights, "line": line}


def _root(config: dict) -> Path:
    root = data_root(config)
    if root is None or not root.is_dir():
        print("no replay data root found (config/backtest.yaml data.roots or MIA_BACKTEST_DATA_DIR)", file=sys.stderr)
        raise SystemExit(2)
    return root


def write_gate_cache(trades: list[dict], regime_rows: list[dict], config: dict, root: Path,
                     as_of: str | None = None) -> str:
    """T-225 Batch 1: compute the regime-matched cells and write them to gate.sqlite3 in one transaction."""
    import logging

    from shared.observability.client import configure
    from backtest.core import gate_store, stats

    telemetry = configure("BACKTEST")
    try:
        gate_store.load_strategies()  # refuses a library without evidence/status
        version = gate_store.gate_config_version()
        logging.getLogger("backtest.core").info("backtest_gate_cache_started", extra={   # T-1188: start + end
            "log_event": "backtest_gate_cache_started",
            "log_fields": {"config_version": version, "trades": len(trades), "as_of": as_of or "all"}})
        result = stats.gate_cells(trades, config, as_of=as_of)
        store = gate_store.GateStore(gate_store.store_path(root, config))
        store.initialize()
        run_id = store.begin_run(version, result["as_of"])
        store.finish_run(run_id, version, result["cells"], regime_rows, result["trials"], result["as_of"],
                         samples=gate_store.pick_samples(trades))   # T-1056: example trades as evidence
        logging.getLogger("backtest.core").info("backtest_gate_cache_written", extra={
            "log_event": "backtest_gate_cache_written",
            "log_fields": {"cells": len(result["cells"]), "trials": result["trials"], "config_version": version,
                              "regime_sessions": len(regime_rows)}})
    finally:
        telemetry.close()
    return run_report.gate_report(result, regime_rows, version, store.path)


class RejectedWriter:
    """Streams rejected-candidate lines (already serialized by the workers, in the serial order) to a temporary file
    and replaces the artifact atomically on a clean exit; on an error the previous artifact stays. T-4095: with
    ``publish_on_exit=False`` (the replay) a clean exit only closes the temporary file, and the caller calls
    ``publish()`` once the run is known valid or ``discard()`` when it is not, so a run that publishes no trades file
    never replaces the rejected-candidates file either (the two are read together)."""

    def __init__(self, path: Path, publish_on_exit: bool = True) -> None:
        self.path = Path(path)
        self.tmp = self.path.with_suffix(self.path.suffix + ".tmp")
        self.publish_on_exit = publish_on_exit
        self.count = 0
        self.no_premium: dict[tuple[str, str], int] = {}   # T-3166: (layer, family) -> PREMIUM_UNAVAILABLE_OR_STALE rows

    def __enter__(self) -> "RejectedWriter":
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.handle = open(self.tmp, "w", encoding="utf-8")
        return self

    def extend_serialized(self, lines) -> None:
        for line in lines:
            self.handle.write(line + "\n")
            self.count += 1
            if '"PREMIUM_UNAVAILABLE_OR_STALE"' in line:
                row = json.loads(line)
                if row.get("reason_code") == "PREMIUM_UNAVAILABLE_OR_STALE":
                    key = (str(row.get("layer")), str(row.get("family")))
                    self.no_premium[key] = self.no_premium.get(key, 0) + 1

    def extend(self, rows) -> None:
        self.extend_serialized(json.dumps(r, separators=(",", ":"), default=str) for r in rows)

    def __exit__(self, kind, value, tb) -> None:
        self.handle.close()
        if kind is not None:
            self.discard()
        elif self.publish_on_exit:
            self.publish()

    def publish(self) -> None:
        self.tmp.replace(self.path)

    def discard(self) -> None:
        self.tmp.unlink(missing_ok=True)


def compute_line(summary: dict) -> str:
    """One line for the run log and the job result: wall time, workers, and how much was recomputed (T-971)."""
    if not summary:
        return "compute: no summary"
    parts = ", ".join(f"{k} {v}" for k, v in sorted((summary.get("subunits") or {}).items()))
    return (f"compute {summary.get('seconds')} s with {summary.get('workers')} worker(s), {summary.get('units')} "
            f"units; {summary.get('computed_sessions')} of {summary.get('sessions')} sub-unit sessions computed "
            f"({'incremental store' if summary.get('incremental') else 'no store'}"
            f"{', full requested' if summary.get('full_requested') else ''}): {parts or '-'}"
            f"{'; ' + str(summary['checkpoint_units']) + ' units from the restarted run checkpoint' if summary.get('checkpoint_units') else ''}"
            f"{'; run checkpoint of the stopped run: ' + summary['checkpoint_reset'] if summary.get('checkpoint_reset') else ''}")


def _report_fetch(summary: dict, config: dict, args) -> int:
    """Exit code and batch result for one fetch run: SESSION_EXPIRED is the single clear exit-77 reason; SOURCE_DOWN
    (T-1739: market-data not reachable / not serving history) is a failed night, exit 1, its error as the last stderr
    line (the batch runner reads a connection error naming market-data as DEPENDENCY_DOWN and tries again while the
    night window lasts); a run that stopped at its budget is a normal resumable night (exit 0); a run inside the
    blackout deferred itself."""
    from shared.contracts.batch_result import report
    if summary.get("status") == "SESSION_EXPIRED":
        from backtest.kite_session import EXIT_KITE_SESSION
        print(summary.get("detail"), file=sys.stderr, flush=True)
        return EXIT_KITE_SESSION
    if summary.get("status") == "SOURCE_DOWN":
        print(f"backtest fetch stopped after {summary.get('requests', 0)} request(s); session "
              f"{summary.get('session') or 'not given'} recorded as missed", file=sys.stderr, flush=True)
        print(summary.get("detail"), file=sys.stderr, flush=True)
        return 1
    if summary.get("status") == "BLACKOUT":
        report(0, 0, None, detail=summary.get("detail") or "inside the Kite blackout", deferred=True)
        print(summary.get("detail"), flush=True)
        return 0
    budget = args.budget_minutes or float((config.get("fetch") or {}).get("max_runtime_minutes", 300))
    requests = int(summary.get("requests") or 0)
    complete, line = 0, f"{requests} requests this run"
    try:   # progress is advice: a failure to compute it never fails the night
        from datetime import date, datetime, timezone

        from backtest.core.data import coverage_end, plan
        # T-2059 / T-2073: the session's day bars are recorded only to its open (provisional), so measured at the
        # clock every day series would look incomplete ("0% complete" after a full fetch, 26 Oct). The backlog is
        # measured as of the coverage this run may record; the provisional session is the next night's re-read.
        session = date.fromisoformat(args.session) if getattr(args, "session", None) else None
        as_of = coverage_end(datetime.now(timezone.utc), "day", session) if session else None
        progress = backfill_progress(plan(config, _root(config), now=as_of, symbols=args.symbols, only=args.only,
                                          since=getattr(args, "since", None)), budget)
        complete, line = progress["series_complete"], f"{requests} requests; {progress['line']}"
        if session:
            line += f" (session {session.isoformat()} day bars provisional: the next chain re-reads them)"
        summary["progress"] = progress
    except Exception as exc:  # noqa: BLE001
        line += f" (progress unavailable: {type(exc).__name__})"
    line += f"; {run_report.backfill_line(summary.get('backfill'))}"   # T-3806 review: always said
    print(line, flush=True)
    report(requests, max(complete, requests), None, detail=line)
    return 0


def single_run_lock(root):
    """One backtest replay at a time per data root (owner 20 Oct: every deploy started its own gate rebuild, three ran
    at once at 400% CPU; the version check missed them because each version has its own store file). An exclusive,
    non-blocking flock on <root>/.backtest-run.lock, held by the process for the whole run and released by the OS when
    it ends or crashes. Returns the open handle, or None when another run holds it."""
    import fcntl
    from pathlib import Path
    path = Path(root) / ".backtest-run.lock"
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = open(path, "a", encoding="utf-8")
    try:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:   # held by another run
        handle.close()
        return None
    except OSError as exc:    # locking unsupported on this filesystem: never block the nightly run because of it
        print(f"backtest run lock unavailable ({type(exc).__name__}); running without it")
    return handle


def replay_inputs(root, config: dict, now=None):
    """P0 data consistency (owner review brief 18 Nov 2026): (input lock handle, refusal in words or None, the input
    manifest at the start). Refused while the settled-close re-read writes the stores (its exclusive input lock) or while
    that session's re-read is due and not complete (input_guard.replay_wait). The handle is kept for the whole run."""
    from backtest.core import incremental
    at = now or input_guard.wall_now()
    wait = input_guard.replay_wait(root, at)
    if wait:
        return None, wait, None
    handle = input_guard.take(root, exclusive=False, role=input_guard.READER)
    if handle is None:
        return None, ("the settled-close re-read is writing the stores now ("
                      f"{input_guard.holder_line(input_guard.holder(root), at)}); asked again later"), None
    return handle, None, incremental.input_manifest(root, config)


def invalidated(root, config: dict, changed: list[str], gate: bool) -> str:
    """P0: a replay whose inputs changed while it ran publishes nothing (no trades file, rejected-candidates file,
    statistics, gate cache or coverage record) and records why in backtest/run_invalidated.json; a gate run queues a clean rebuild for the jobs
    loop (stale_check.request_rebuild). The finished units stay in the unit store, each under its own input digest, so
    the recompute reuses every unit whose inputs did not change. Returns the plain line."""
    import json
    import logging
    from datetime import datetime
    from pathlib import Path
    import shared.session
    line = ("backtest run INVALIDATED: its input files changed while it ran (" + "; ".join(changed)
            + "), so it read a mixed set; nothing was published"
            + (" and a clean rebuild is queued" if gate else "") + "; the current results stay as they were")
    record = {"at": datetime.now(shared.session.IST).isoformat(timespec="seconds"), "changed": changed,
              "gate": bool(gate), "line": line}
    path = Path(root) / INVALIDATED_FILE
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(record), encoding="utf-8")
        tmp.replace(path)
    except OSError as exc:
        line += f" (the record could not be written: {type(exc).__name__})"
    if gate:
        try:
            from backtest.core import stale_check
            stale_check.request_rebuild(root, stale_check.status(), by="inputs changed during the run")
        except Exception as exc:  # noqa: BLE001 - the chain's own retry still runs it again; the line says so
            line += f" (the rebuild could not be queued: {type(exc).__name__}; the next chain recomputes it)"
    logging.getLogger("backtest.core").warning("backtest_run_invalidated", extra={
        "log_event": "backtest_run_invalidated", "log_fields": {"changed": changed[:10], "gate": bool(gate),
                                                                 "line": line}})
    return line


def _session_date(text: str):
    from datetime import date
    return date.fromisoformat(text)


def _stage_refetch(config: dict, args) -> str | None:
    """T-2969: stage the whole-span refetch of each named series (data.stage_whole_refetch), refused in the change freeze
    and the fetch blackout (data.fetch_refusal) or without named symbols and intervals; the fetch that follows asks."""
    from datetime import datetime
    from backtest.core.data import IST, Cache, fetch_refusal, stage_whole_refetch
    if not args.symbols or not args.only:
        return "--refetch-whole needs --symbols and --only"
    kinds = [k for k in args.only if k in ("day", "5minute", "minute")]
    if kinds != list(args.only):
        return "--refetch-whole takes the stored bar intervals only (day, 5minute, minute)"
    now = datetime.now(IST)
    refused = fetch_refusal(now, config)
    if refused:
        return refused
    cache = Cache(_root(config), config)
    for kind in kinds:
        for symbol in args.symbols:
            staged = stage_whole_refetch(cache, kind, symbol, now)
            print(f"{kind} {symbol}: whole-span refetch {'staged' if staged else 'already staged: continued'}", flush=True)
    return None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    f = sub.add_parser("fetch", help="incremental Kite historical fetch (blackout + rate limit enforced)")
    f.add_argument("--symbols", nargs="*")
    f.add_argument("--only", nargs="*", choices=["day", "5minute", "minute", "options", "futures_continuous", "backfill"])
    f.add_argument("--plan", action="store_true", help="print the fetch plan (requests, time, disk); no request")
    f.add_argument("--budget-minutes", type=float, default=None,
                   help="stop this run after this many minutes (resumable); default fetch.max_runtime_minutes")
    f.add_argument("--session", help="the batch session (YYYY-MM-DD) to record as missed when the run stops early")
    f.add_argument("--from", dest="since", type=_session_date,
                   help="first session to ask (YYYY-MM-DD) instead of each interval's configured days back")
    f.add_argument("--refetch-whole", action="store_true",
                   help="T-2969: refetch the whole stored span of --symbols for the --only intervals (staged, swapped in "
                        "when complete); off-market only")
    r = sub.add_parser("run", help="replay the idea families and write trades + statistics")
    r.add_argument("--symbols", nargs="*")
    r.add_argument("--intervals", nargs="*", choices=["5minute", "minute"])
    r.add_argument("--layers", nargs="*", choices=["REAL_OPTION", "MODELLED", "EQUITY"])
    r.add_argument("--gate", action="store_true", help="also write the T-225 gate cell cache (gate.sqlite3)")
    r.add_argument("--as-of", help="decision date for the gate cells (default: every completed horizon)")
    r.add_argument("--workers", type=int, default=None,
                   help="worker processes (default MIA_BACKTEST_WORKERS, else parallel.workers, else min(4, CPUs-1);"
                        " at most half the CPUs inside market hours)")
    r.add_argument("--full", action="store_true",
                   help="recompute every session (ignore the incremental store, then rewrite it)")
    r.add_argument("--no-store", action="store_true", help="neither read nor write the incremental store")
    p = sub.add_parser("report", help="print the stored statistics")
    p.add_argument("--symbol")
    q = sub.add_parser("lookup", help="what the approval card shows for one idea")
    q.add_argument("symbol")
    q.add_argument("family")
    q.add_argument("side", choices=["CE", "PE"])
    sub.add_parser("multileg-check", help="T-3529: validate the multi-leg research templates and list the registered "
                                          "rows and their controls (no data read; the run is backtest.multileg_research)")
    args = parser.parse_args(argv)
    if args.command == "multileg-check":
        from backtest.core import multileg
        cfg = multileg.load_config()
        for row in multileg.registered_rows(cfg):
            print(f"{row['name']} (control {row['control']}): {row['status']}")
        return 0
    from shared.observability.container_stream import mirror_to_container
    mirror_to_container()   # T-3417: a run started by hand (docker exec) also shows in `docker logs`
    config = load_config()

    if args.command == "fetch" and args.plan:
        from backtest.core.data import format_plan, plan
        result = plan(config, _root(config), symbols=args.symbols, only=args.only, since=args.since)
        print(format_plan(result))
        budget = args.budget_minutes or float((config.get("fetch") or {}).get("max_runtime_minutes", 300))
        print(backfill_progress(result, budget)["line"])
        return 0

    if args.command == "fetch":
        from shared.observability.client import configure
        from backtest.core.data import fetch
        if args.refetch_whole:
            refused = _stage_refetch(config, args)
            if refused:
                print(f"refetch not started: {refused}", file=sys.stderr, flush=True)
                return 1
        if args.budget_minutes:
            config = {**config, "fetch": {**(config.get("fetch") or {}), "max_runtime_minutes": args.budget_minutes}}
        telemetry = configure("BACKTEST")
        try:
            summary = asyncio.run(fetch(config, _root(config), args.symbols, args.only, session=args.session,
                                        since=args.since))
        finally:
            telemetry.close()
        print(json.dumps(summary, indent=1))
        return _report_fetch(summary, config, args)

    if args.command == "run":
        from shared.contracts.ideas_params import load_params
        from backtest.core import engine, stats
        from option_charges import backtest_costs, load_costs
        from backtest.splits import load_validation
        root = _root(config)
        run_lock = single_run_lock(root)
        if run_lock is None:   # owner 20 Oct: three identical rebuilds (one per deploy) ran at once, 400% CPU
            # T-2098 (26 Oct: the nightly backtest_run found the deploy's stale-cache rebuild holding the lock, exited 0
            # without a result and was recorded "exited 0 but reported no result"): refusing is a real failure with its
            # reason, so the scheduler retries it after the back-off and the night rest waits for it.
            print("backtest run not started: another backtest run (a deploy's stale-cache rebuild or a manual run) holds "
                  f"{root / '.backtest-run.lock'}; it writes the same cache, this run did nothing",
                  file=sys.stderr, flush=True)
            return 1
        # P0 data consistency (18 Nov 2026): never beside the settled-close re-read, never before it on its morning
        inputs_lock, refused, manifest = replay_inputs(root, config)   # noqa: F841 - the lock is held for the whole run
        if refused:
            print(f"backtest run not started: {refused}; this run did nothing", file=sys.stderr, flush=True)
            return 1
        started = clock.monotonic()
        out = run_report.RunOutput(root, config, started)   # T-3805: owner log + the run's detail file
        # T-1738: which session each data layer holds, read BEFORE the replay (the data this run uses); written for
        # the gate run below so the Backtest page states the data dates, never the run's finish time
        from backtest.core import coverage
        data_coverage = coverage.build(root, config)
        regime_rows: list[dict] = []
        not_evaluated: list[dict] = []
        data = config.get("data") or {}
        summary: dict = {}
        # T-971: rejected candidates stream to disk in the serial order (they were held in memory for the whole run)
        with RejectedWriter(root / data.get("rejected_candidates_file", "backtest/rejected_candidates.jsonl"),
                            publish_on_exit=False) as rows:
            trades = engine.run(config, root, args.symbols, args.intervals, args.layers,
                                progress=lambda line: print(line, flush=True), regime_rows=regime_rows,
                                rejected_candidates=rows, not_evaluated=not_evaluated, workers=args.workers,
                                incremental=False if args.no_store else None, full=args.full, summary=summary)
        out.detail(compute_line(summary))
        # the inputs the replay keyed its checkpoint on (after its own stored-universe build), else those at the start
        manifest = summary.pop("input_manifest", None) or manifest
        changed = input_guard.changed_inputs(manifest, root, config) if manifest is not None else []
        if changed:   # the replay read a mixed set of inputs: nothing published, a clean recompute queued
            rows.discard()   # T-4095: its rejected candidates neither (the stored file stays the stored trades' own)
            print(invalidated(root, config, changed, args.gate), file=sys.stderr, flush=True)
            return 1
        rows.publish()
        engine.write_trades(trades, root / data.get("trades_file", "backtest/trades.jsonl"))
        validation = load_validation()
        params = load_params()
        meta = {"costs_version": load_costs()["config_version"], "ideas_version": params["config_version"],
                "horizon_sessions": (validation.get("labelling") or {}).get("horizon_sessions"),
                # T-2735: each family's label horizon (option cards: same day by the plan exit) and the slippage basis
                # T-2874: a stock family's is its Flash idea's own holding period, never the option horizon
                "label_horizons": {f: engine.family_horizon(f, "BUY", validation.get("labelling") or {}, params)["label"]
                                   for f in (config.get("engine") or {}).get("families") or []},
                "slippage_source": backtest_costs(load_costs())["slippage_source"],
                "target_fill": "touch, no quote",   # T-3132 (finding 8): a backtest target counts on a candle touch
                # T-1581: the stock layer labels each idea over its own holding period (option layers: the line above)
                "equity_horizon_sessions": engine.equity_horizon_sessions(params),
                "ambiguous_bar_rule": (validation.get("labelling") or {}).get("ambiguous_bar_rule"),
                "lots": (config.get("engine") or {}).get("lots", 1), "symbols": args.symbols or "ALL",
                "elapsed_seconds": round(clock.monotonic() - started, 1),
                # coverage gaps the replay refused to fill with a later catalogue / universe (never a pass)
                "not_evaluated": engine.not_evaluated_summary(not_evaluated),
                # T-3166: the paper trials' planned trades with and without premium bars to price them
                "trial_premium_coverage": engine.trial_premium_coverage(trades, rows.no_premium),
                # T-2756: how many trades stand on each point-in-time basis (monthly list and survivors counted apart)
                "evidence_basis": stats.evidence_basis_counts(trades),
                "data_coverage": data_coverage,
                # T-1741: sessions filled from Kite data on disk because the backtest cache lacked them (labelled)
                "filled": summary.get("filled")}
        result = stats.build(trades, config, meta)
        stats.write(result, root / data.get("stats_file", "backtest/stats.json"))
        out.detail(run_report.report(result))
        gaps = meta["not_evaluated"]
        from shared.contracts.batch_result import report as job_report
        job_report(len(trades), len(trades), None, detail=f"{len(trades)} trades replayed, statistics written; "
                   f"{run_report.not_tested_line(gaps)}; {compute_line(summary)}")
        if not trades:   # T-252: an empty replay is a failed night, not a success with empty statistics
            out.finish(result, gaps, 0, gate=False)
            print("FAILED: the replay produced no trades (history missing for the configured universe?)",
                  file=sys.stderr, flush=True)
            return 1
        if args.gate:
            out.detail(write_gate_cache(trades, regime_rows, config, root, args.as_of))
            coverage.write(data_coverage, coverage.path(root, config))
            out.detail(f"data coverage: as of {data_coverage['as_of_session']}, newest session "
                       f"{data_coverage['newest_session']}")
        out.finish(result, gaps, len(trades), gate=args.gate, data_as_of=data_coverage.get("as_of_session"))
        return 0

    if args.command == "report":
        path = _root(config) / (config.get("data") or {}).get("stats_file", "backtest/stats.json")
        if not path.is_file():
            print("no statistics yet: run `python -m backtest.core.cli run`", file=sys.stderr)
            return 1
        print(run_report.report(json.loads(path.read_text(encoding="utf-8")), args.symbol))
        return 0

    from backtest.core.lookup import backtest_for
    print(json.dumps(backtest_for(args.symbol, args.family, args.side, "OPTION", config=config), indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
