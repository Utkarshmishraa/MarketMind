"""Backtest evidence CLI (T-190). Read-only Kite use; nothing here places orders or approves trades.

    python -m replay_lab.backtest.cli fetch [--symbols RELIANCE NIFTY] [--only day 5minute minute options] [--plan]
    python -m replay_lab.backtest.cli run [--symbols ...] [--intervals 5minute minute]
                                          [--layers REAL_OPTION MODELLED EQUITY] [--gate [--as-of YYYY-MM-DD]]
                                          [--workers N] [--full] [--no-store]   (T-971: parallel, incremental)
    python -m replay_lab.backtest.cli report [--symbol RELIANCE]
    python -m replay_lab.backtest.cli lookup RELIANCE STAGED_BREAKOUT CE

`fetch --plan` prints requests, Kite time and disk for the configured history without any request or credential,
and the backfill progress (percent of symbol series complete, nights remaining at the per-night budget).
`fetch --budget-minutes N` caps one night's run (the nightly batch passes less than its job timeout, so the run stops
itself cleanly, resumable, instead of being killed): the multi-night T-225 backfill can then never starve the jobs
that label the evening's session, which run before it.
`run --gate` also writes the T-225 regime-matched cell cache (gate.sqlite3); it does not gate anything (Batch 2).

`fetch --session YYYY-MM-DD` (the nightly batch passes its session) records that session as missed when the run stops
for a dead Kite login or a down market-data (T-1739), in <data root>/backtest/fetch_progress.json "missed".
`fetch --tail --session D --finish-by 17:00` (T-1740, the evening `backtest_tail` batch job) takes session D in the same
evening, while the day's Kite login is known to be good: only once D's day bars are final
(market_schedule.bars_final_at, ~16:05 IST; earlier = deferred), forward from each series' coverage only, stopping at the
finish time; D is recorded as provisional, so the 01:30 night fetch re-reads it (late corrections) and backfills the rest.
Every fetch records coverage only up to bar finality (data.coverage_end).

Exit codes: 0 done (a fetch stopped by the blackout / runtime cap is resumable and still 0), 1 error (also: market-data
not reachable or not serving history, the run stopped at once; its last stderr line names the error), 2 no data root,
77 Kite login not valid (the first login answer stops the run: replay_lab.kite_session.EXIT_KITE_SESSION).
"""
from __future__ import annotations

import argparse
import asyncio
import json
import math
import sys
import time as clock
from pathlib import Path

from replay_lab.backtest import data_root, load_config


def backfill_progress(plan_result: dict, budget_minutes: float) -> dict:
    """Percent of symbol series complete and nights left at ``budget_minutes`` of Kite time per night (options excluded:
    their request count is a per-run cap, not a backlog)."""
    rows = [r for r in plan_result["rows"] if r["kind"] != "options" and r.get("symbols")]
    total = sum(r["symbols"] for r in rows)
    complete = sum(r.get("already_complete", 0) for r in rows)
    requests = sum(r["requests"] for r in rows)
    per_night = max(1.0, budget_minutes * 60 * float(plan_result["rate_limit_per_second"]))
    nights = math.ceil(requests / per_night) if requests else 0
    percent = round(100.0 * complete / total, 1) if total else 100.0
    return {"series_total": total, "series_complete": complete, "percent_complete": percent,
            "requests_remaining": requests, "nights_remaining": nights, "budget_minutes": budget_minutes,
            "line": f"backfill {percent:g}% of {total} series complete, {requests:,} requests left, "
                    f"{nights} night(s) remaining at {budget_minutes:g} min/night"}


def _root(config: dict) -> Path:
    root = data_root(config)
    if root is None or not root.is_dir():
        print("no replay data root found (config/backtest.yaml data.roots or MIA_BACKTEST_DATA_DIR)", file=sys.stderr)
        raise SystemExit(2)
    return root


def not_evaluated_line(summary: dict) -> str:
    """One line for the run log and the job result: how many symbol-sessions were NOT_EVALUATED and why."""
    if not summary.get("symbol_sessions"):
        return "not evaluated: 0 symbol-sessions"
    reasons = ", ".join(f"{code} {n}" for code, n in sorted(summary["by_reason"].items()))
    return (f"not evaluated (no point-in-time catalogue/universe, never a pass): {summary['symbol_sessions']} "
            f"symbol-sessions across {summary['symbols']} symbols ({reasons})")


def _fmt(s: dict | None) -> str:
    # T-1596: trades whose holding window has not closed are counted beside n, never inside it
    still_open = f"  (+{s['still_open']} still open)" if s and s.get("still_open") else ""
    if not s or not s.get("n"):
        return "n=0" + still_open
    t = s.get("avg_time_to_t1_minutes")
    return (f"n={s['n']:<5}{still_open} T1 {s['t1_rate'] * 100:5.1f}%  exp Rs {s['expectancy_rupees']:>9,.0f}  "
            f"total Rs {s['total_rupees']:>11,.0f}  worst Rs {s['worst_trade_rupees']:>9,.0f}  "
            f"worst day Rs {s['worst_day_rupees']:>9,.0f}  maxDD Rs {s['max_drawdown_rupees']:>10,.0f}  "
            f"T1 in {t if t is not None else '-'} min  {s['from']}..{s['to']} ({s['sessions']} sessions)")


def horizon_text(stats: dict) -> str:
    """T-1838: the labelling horizons the stats were built with: option layers use validation.yaml labelling, the stock
    layer each idea's own holding period (T-1581). The header used to print only the option horizon."""
    text = f"option horizon {stats.get('horizon_sessions')} sessions"
    equity = stats.get("equity_horizon_sessions") or {}
    if equity:
        text += ", stock horizon " + " / ".join(f"{k.lower()} {v}" for k, v in equity.items()) + " sessions"
    return text


def report(stats: dict, symbol: str | None = None) -> str:
    lines = [f"backtest stats generated {stats.get('generated_at')} (config {stats.get('config_version')}, "
             f"costs {stats.get('costs_version')}, {horizon_text(stats)}, "
             f"{stats.get('lots')} lot, holdout {stats.get('holdout_fraction')})"]
    for key, period in (stats.get("layers") or {}).items():
        lines.append(f"  layer {key}: {period['trades']} trades; development {period['development']['from']}.."
                     f"{period['development']['to']} ({period['development']['sessions']} sessions), holdout "
                     f"{period['holdout']['from']}..{period['holdout']['to']} ({period['holdout']['sessions']})")
    source = ((stats.get("symbols") or {}).get(symbol) or {}) if symbol else stats.get("universe") or {}
    lines.append(f"\n{'symbol ' + symbol if symbol else 'universe'} (rupees per 1 lot after costs):")
    for group in sorted(source):
        for key, split in sorted(source[group].items()):
            lines.append(f"  {group:<26} {key:<20} DEV  {_fmt(split.get('development'))}")
            lines.append(f"  {'':<26} {'':<20} HOLD {_fmt(split.get('holdout'))}")
    if not symbol:
        lines.append("\nby NIFTY daily trend (development):")
        for group, labels in sorted((stats.get("regime") or {}).items()):
            for label, layers in sorted(labels.items()):
                for key, split in sorted(layers.items()):
                    lines.append(f"  {group:<26} {label:<11} {key:<18} {_fmt(split.get('development'))}")
    return "\n".join(lines)


def write_gate_cache(trades: list[dict], regime_rows: list[dict], config: dict, root: Path,
                     as_of: str | None = None) -> str:
    """T-225 Batch 1: compute the regime-matched cells and write them to gate.sqlite3 in one transaction."""
    import logging

    from market_observability.client import configure
    from replay_lab.backtest import gate_store, stats

    telemetry = configure("BACKTEST")
    try:
        library = gate_store.load_strategies()  # refuses a library without evidence/status
        version = gate_store.gate_config_version()
        logging.getLogger("replay_lab.backtest").info("backtest_gate_cache_started", extra={   # T-1188: start + end
            "log_event": "backtest_gate_cache_started",
            "log_fields": {"config_version": version, "trades": len(trades), "as_of": as_of or "all"}})
        result = stats.gate_cells(trades, config, as_of=as_of)
        store = gate_store.GateStore(gate_store.store_path(root, config))
        store.initialize()
        run_id = store.begin_run(version, result["as_of"])
        store.finish_run(run_id, version, result["cells"], regime_rows, result["trials"], result["as_of"],
                         samples=gate_store.pick_samples(trades))   # T-1056: example trades as evidence
        logging.getLogger("replay_lab.backtest").info("backtest_gate_cache_written", extra={
            "log_event": "backtest_gate_cache_written",
            "log_fields": {"cells": len(result["cells"]), "trials": result["trials"], "config_version": version,
                              "regime_sessions": len(regime_rows)}})
    finally:
        telemetry.close()
    return gate_report(result, regime_rows, version, library, store.path)


def gate_report(result: dict, regime_rows: list[dict], version: str, library: dict, path: Path) -> str:
    cells = result["cells"]
    lines = [f"\ngate cache {path} (config_version {version}, as of {result['as_of'] or 'all completed horizons'}): "
             f"{len(cells)} cells, {result['trials']} symbol cells (trials), {result['trades_used']} development "
             f"trades, {len(regime_rows)} regime sessions, walk-forward month folds {result['folds'] or 'none'}"]
    by_scope: dict[str, int] = {}
    for c in cells:
        by_scope[c["scope"]] = by_scope.get(c["scope"], 0) + 1
    lines.append("  cells by scope: " + ", ".join(f"{k} {v}" for k, v in sorted(by_scope.items())))
    families = library.get("families") or {}
    lines.append("  universe cells (development, rupees per trade after costs; status from config/strategies.yaml):")
    for c in (c for c in cells if c["scope"] == "UNIVERSE"):
        ci = (f"CI [{c['ci_low']:,.0f}, {c['ci_high']:,.0f}] p {c['p_value']:.2f}" if c.get("ci_low") is not None
              else "CI -")
        wf = f"wf+ {c['wf_positive_share']:.2f}/{c['wf_folds']}" if c.get("wf_folds") else "wf -"
        status = (families.get(c["family"]) or {}).get("status", "UNMAPPED")
        lines.append(f"    {c['family']:<19} {c['side']:<4} {c['layer']:<18} {c['regime_key']:<33} n={c['n']:<5} "
                     f"exp {c.get('expectancy', 0):>9,.0f}  {ci}  {wf}  [{status}]")
    return "\n".join(lines)


class RejectedWriter:
    """Streams rejected-candidate lines (already serialized by the workers, in the serial order) to a temporary file
    and replaces the artifact atomically on a clean exit; on an error the previous artifact stays."""

    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self.tmp = self.path.with_suffix(self.path.suffix + ".tmp")
        self.count = 0

    def __enter__(self) -> "RejectedWriter":
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.handle = open(self.tmp, "w", encoding="utf-8")
        return self

    def extend_serialized(self, lines) -> None:
        for line in lines:
            self.handle.write(line + "\n")
            self.count += 1

    def extend(self, rows) -> None:
        self.extend_serialized(json.dumps(r, separators=(",", ":"), default=str) for r in rows)

    def __exit__(self, kind, value, tb) -> None:
        self.handle.close()
        if kind is None:
            self.tmp.replace(self.path)
        else:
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
            f"{'; ' + str(summary['checkpoint_units']) + ' units from the restarted run checkpoint' if summary.get('checkpoint_units') else ''}")


def _report_fetch(summary: dict, config: dict, args) -> int:
    """Exit code and batch result for one fetch run: SESSION_EXPIRED is the single clear exit-77 reason; SOURCE_DOWN
    (T-1739: market-data not reachable / not serving history) is a failed night, exit 1, its error as the last stderr
    line (the batch runner reads a connection error naming market-data as DEPENDENCY_DOWN and tries again while the
    night window lasts); a run that stopped at its budget is a normal resumable night (exit 0); a run inside the
    blackout deferred itself."""
    from batch_scheduler.result import report
    if summary.get("status") == "SESSION_EXPIRED":
        from replay_lab.kite_session import EXIT_KITE_SESSION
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

        from replay_lab.backtest.data import coverage_end, plan
        # T-2059: the tail records its session only to the session's open (provisional, the night re-reads it), so
        # measured at the clock every series looked incomplete ("0% complete" after a full tail, 26 Oct). The backlog
        # is measured as of the coverage the tail may record; the provisional session is the night's re-read.
        tail = date.fromisoformat(args.session) if getattr(args, "tail", False) and args.session else None
        as_of = coverage_end(datetime.now(timezone.utc), "day", tail) if tail else None
        progress = backfill_progress(plan(config, _root(config), now=as_of, symbols=args.symbols, only=args.only),
                                     budget)
        complete, line = progress["series_complete"], f"{requests} requests; {progress['line']}"
        if tail:
            line += f" (session {tail.isoformat()} provisional: the night fetch re-reads it)"
        summary["progress"] = progress
    except Exception as exc:  # noqa: BLE001
        line += f" (progress unavailable: {type(exc).__name__})"
    print(line, flush=True)
    report(requests, max(complete, requests), None, detail=line)
    return 0


def _tail_start(args, now=None) -> dict | int:
    """T-1740: the fetch arguments of an evening tail run ({} for a normal fetch), or the exit code when it does not
    run: day bars not final yet = DEFERRED (the next batch pass tries again); past the finish time = done (exit 0, the
    night fetch brings the session). Exit 2 for a tail without --session / --finish-by (configuration error)."""
    if not getattr(args, "tail", False):
        return {}
    from datetime import date, datetime, timezone

    from batch_scheduler.result import report
    from replay_lab.backtest.data import finish_time, tail_decision
    if not args.session or not args.finish_by:
        print("fetch --tail needs --session YYYY-MM-DD and --finish-by", file=sys.stderr)
        return 2
    session = date.fromisoformat(args.session)
    try:
        stop_at = finish_time(session, args.finish_by)
    except ValueError as exc:
        print(f"fetch --tail: {exc}", file=sys.stderr)
        return 2
    decision = tail_decision(session, now or datetime.now(timezone.utc), stop_at)
    if decision["state"] == "NOT_FINAL":
        report(0, 0, None, detail=decision["detail"], deferred=True)
    elif decision["state"] == "TOO_LATE":
        report(0, 0, 0, detail=decision["detail"])   # expected 0: nothing due, not a failure
    if decision["state"] != "RUN":
        print(decision["detail"], flush=True)
        return 0
    return {"tail": session, "stop_at": decision["stop_at"]}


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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    f = sub.add_parser("fetch", help="incremental Kite historical fetch (blackout + rate limit enforced)")
    f.add_argument("--symbols", nargs="*")
    f.add_argument("--only", nargs="*", choices=["day", "5minute", "minute", "options"])
    f.add_argument("--plan", action="store_true", help="print the fetch plan (requests, time, disk); no request")
    f.add_argument("--budget-minutes", type=float, default=None,
                   help="stop this run after this many minutes (resumable); default fetch.max_runtime_minutes")
    f.add_argument("--session", help="the batch session (YYYY-MM-DD) to record as missed when the run stops early")
    f.add_argument("--tail", action="store_true",
                   help="T-1740 evening tail: only the newest session (--session), once its day bars are final; "
                        "the night fetch re-reads it")
    f.add_argument("--finish-by", help="with --tail: stop at this IST time of the session (HH:MM or a schedule anchor)")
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
    args = parser.parse_args(argv)
    config = load_config()

    if args.command == "fetch" and args.plan:
        from replay_lab.backtest.data import format_plan, plan
        result = plan(config, _root(config), symbols=args.symbols, only=args.only)
        print(format_plan(result))
        budget = args.budget_minutes or float((config.get("fetch") or {}).get("max_runtime_minutes", 300))
        print(backfill_progress(result, budget)["line"])
        return 0

    if args.command == "fetch":
        from market_observability.client import configure
        from replay_lab.backtest.data import fetch
        if args.budget_minutes:
            config = {**config, "fetch": {**(config.get("fetch") or {}), "max_runtime_minutes": args.budget_minutes}}
        tail = _tail_start(args)
        if isinstance(tail, int):
            return tail
        telemetry = configure("BACKTEST")
        try:
            summary = asyncio.run(fetch(config, _root(config), args.symbols, args.only, session=args.session,
                                        **tail))
        finally:
            telemetry.close()
        print(json.dumps(summary, indent=1))
        return _report_fetch(summary, config, args)

    if args.command == "run":
        from orchestrator.ideas.lifecycle import time_limit_sessions
        from orchestrator.ideas.params import load_params
        from replay_lab.backtest import engine, stats
        from replay_lab.outcomes import load_costs
        from replay_lab.splits import load_validation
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
        started = clock.monotonic()
        # T-1738: which session each data layer holds, read BEFORE the replay (the data this run uses); written for
        # the gate run below so the Backtest page states the data dates, never the run's finish time
        from replay_lab.backtest import coverage
        data_coverage = coverage.build(root, config)
        regime_rows: list[dict] = []
        not_evaluated: list[dict] = []
        data = config.get("data") or {}
        summary: dict = {}
        # T-971: rejected candidates stream to disk in the serial order (they were held in memory for the whole run)
        with RejectedWriter(root / data.get("rejected_candidates_file", "backtest/rejected_candidates.jsonl")) as rows:
            trades = engine.run(config, root, args.symbols, args.intervals, args.layers,
                                progress=lambda line: print(line, flush=True), regime_rows=regime_rows,
                                rejected_candidates=rows, not_evaluated=not_evaluated, workers=args.workers,
                                incremental=False if args.no_store else None, full=args.full, summary=summary)
        print(compute_line(summary), flush=True)
        engine.write_trades(trades, root / data.get("trades_file", "backtest/trades.jsonl"))
        validation = load_validation()
        params = load_params()
        meta = {"costs_version": load_costs()["config_version"], "ideas_version": params["config_version"],
                "horizon_sessions": (validation.get("labelling") or {}).get("horizon_sessions"),
                # T-1581: the stock layer labels each idea over its own holding period (option layers: the line above)
                "equity_horizon_sessions": {h: time_limit_sessions(h, params) for h in ("FLASH", "SHORT_TERM",
                                                                                        "INTRADAY")},
                "ambiguous_bar_rule": (validation.get("labelling") or {}).get("ambiguous_bar_rule"),
                "lots": (config.get("engine") or {}).get("lots", 1), "symbols": args.symbols or "ALL",
                "elapsed_seconds": round(clock.monotonic() - started, 1),
                # coverage gaps the replay refused to fill with a later catalogue / universe (never a pass)
                "not_evaluated": engine.not_evaluated_summary(not_evaluated),
                "data_coverage": data_coverage,
                # T-1741: sessions filled from Kite data on disk because the backtest cache lacked them (labelled)
                "filled": summary.get("filled")}
        result = stats.build(trades, config, meta)
        stats.write(result, root / data.get("stats_file", "backtest/stats.json"))
        print(report(result))
        gaps = meta["not_evaluated"]
        gap_line = not_evaluated_line(gaps)
        print(gap_line, flush=True)
        from batch_scheduler.result import report as job_report
        job_report(len(trades), len(trades), None,
                   detail=f"{len(trades)} trades replayed, statistics written; {gap_line}; {compute_line(summary)}")
        if not trades:   # T-252: an empty replay is a failed night, not a success with empty statistics
            print("FAILED: the replay produced no trades (history missing for the configured universe?)",
                  file=sys.stderr, flush=True)
            return 1
        if args.gate:
            print(write_gate_cache(trades, regime_rows, config, root, args.as_of))
            coverage.write(data_coverage, coverage.path(root, config))
            print(f"data coverage: as of {data_coverage['as_of_session']}, newest session "
                  f"{data_coverage['newest_session']}", flush=True)
        return 0

    if args.command == "report":
        path = _root(config) / (config.get("data") or {}).get("stats_file", "backtest/stats.json")
        if not path.is_file():
            print("no statistics yet: run `python -m replay_lab.backtest.cli run`", file=sys.stderr)
            return 1
        print(report(json.loads(path.read_text(encoding="utf-8")), args.symbol))
        return 0

    from replay_lab.backtest.lookup import backtest_for
    print(json.dumps(backtest_for(args.symbol, args.family, args.side, "OPTION", config=config), indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
