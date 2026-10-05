"""Backtest evidence CLI (T-190). Read-only Kite use; nothing here places orders or approves trades.

    python -m replay_lab.backtest.cli fetch [--symbols RELIANCE NIFTY] [--only day 5minute minute options] [--plan]
    python -m replay_lab.backtest.cli run [--symbols ...] [--intervals 5minute minute]
                                          [--layers REAL_OPTION MODELLED EQUITY] [--gate [--as-of YYYY-MM-DD]]
    python -m replay_lab.backtest.cli report [--symbol RELIANCE]
    python -m replay_lab.backtest.cli lookup RELIANCE STAGED_BREAKOUT CE

`fetch --plan` prints requests, Kite time and disk for the configured history without any request or credential.
`run --gate` also writes the T-225 regime-matched cell cache (gate.sqlite3); it does not gate anything (Batch 2).

Exit codes: 0 done (a fetch stopped by the blackout / runtime cap is resumable and still 0), 1 error,
2 Kite session expired (fetch) or no data root.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time as clock
from pathlib import Path

from replay_lab.backtest import data_root, load_config


def _root(config: dict) -> Path:
    root = data_root(config)
    if root is None or not root.is_dir():
        print("no replay data root found (config/backtest.yaml data.roots or MIA_BACKTEST_DATA_DIR)", file=sys.stderr)
        raise SystemExit(2)
    return root


def _fmt(s: dict | None) -> str:
    if not s or not s.get("n"):
        return "n=0"
    t = s.get("avg_time_to_t1_minutes")
    return (f"n={s['n']:<5} T1 {s['t1_rate'] * 100:5.1f}%  exp Rs {s['expectancy_rupees']:>9,.0f}  "
            f"total Rs {s['total_rupees']:>11,.0f}  worst Rs {s['worst_trade_rupees']:>9,.0f}  "
            f"worst day Rs {s['worst_day_rupees']:>9,.0f}  maxDD Rs {s['max_drawdown_rupees']:>10,.0f}  "
            f"T1 in {t if t is not None else '-'} min  {s['from']}..{s['to']} ({s['sessions']} sessions)")


def report(stats: dict, symbol: str | None = None) -> str:
    lines = [f"backtest stats generated {stats.get('generated_at')} (config {stats.get('config_version')}, "
             f"costs {stats.get('costs_version')}, horizon {stats.get('horizon_sessions')} sessions, "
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
        result = stats.gate_cells(trades, config, as_of=as_of)
        store = gate_store.GateStore(gate_store.store_path(root, config))
        store.initialize()
        run_id = store.begin_run(version, result["as_of"])
        store.finish_run(run_id, version, result["cells"], regime_rows, result["trials"], result["as_of"])
        logging.getLogger("replay_lab.backtest").info("backtest_gate_cache_written", extra={
            "athena_event": "backtest_gate_cache_written",
            "athena_fields": {"cells": len(result["cells"]), "trials": result["trials"], "config_version": version,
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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    f = sub.add_parser("fetch", help="incremental Kite historical fetch (blackout + rate limit enforced)")
    f.add_argument("--symbols", nargs="*")
    f.add_argument("--only", nargs="*", choices=["day", "5minute", "minute", "options"])
    f.add_argument("--plan", action="store_true", help="print the fetch plan (requests, time, disk); no request")
    r = sub.add_parser("run", help="replay the idea families and write trades + statistics")
    r.add_argument("--symbols", nargs="*")
    r.add_argument("--intervals", nargs="*", choices=["5minute", "minute"])
    r.add_argument("--layers", nargs="*", choices=["REAL_OPTION", "MODELLED", "EQUITY"])
    r.add_argument("--gate", action="store_true", help="also write the T-225 gate cell cache (gate.sqlite3)")
    r.add_argument("--as-of", help="decision date for the gate cells (default: every completed horizon)")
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
        print(format_plan(plan(config, _root(config), symbols=args.symbols, only=args.only)))
        return 0

    if args.command == "fetch":
        from market_observability.client import configure
        from replay_lab.backtest.data import fetch
        telemetry = configure("BACKTEST")
        try:
            summary = asyncio.run(fetch(config, _root(config), args.symbols, args.only))
        finally:
            telemetry.close()
        print(json.dumps(summary, indent=1))
        if summary.get("status") == "SESSION_EXPIRED":
            # One clear reason for the batch runner (EXIT_KITE_SESSION: recorded, not retried).
            from replay_lab.kite_session import EXIT_KITE_SESSION
            print(summary.get("detail"), file=sys.stderr, flush=True)
            return EXIT_KITE_SESSION
        return 0

    if args.command == "run":
        from orchestrator.ideas.params import load_params
        from replay_lab.backtest import engine, stats
        from replay_lab.outcomes import load_costs
        from replay_lab.splits import load_validation
        root = _root(config)
        started = clock.monotonic()
        regime_rows: list[dict] = []
        trades = engine.run(config, root, args.symbols, args.intervals, args.layers,
                            progress=lambda line: print(line, flush=True), regime_rows=regime_rows)
        data = config.get("data") or {}
        engine.write_trades(trades, root / data.get("trades_file", "backtest/trades.jsonl"))
        validation = load_validation()
        meta = {"costs_version": load_costs()["config_version"], "ideas_version": load_params()["config_version"],
                "horizon_sessions": (validation.get("labelling") or {}).get("horizon_sessions"),
                "ambiguous_bar_rule": (validation.get("labelling") or {}).get("ambiguous_bar_rule"),
                "lots": (config.get("engine") or {}).get("lots", 1), "symbols": args.symbols or "ALL",
                "elapsed_seconds": round(clock.monotonic() - started, 1)}
        result = stats.build(trades, config, meta)
        stats.write(result, root / data.get("stats_file", "backtest/stats.json"))
        print(report(result))
        if args.gate:
            print(write_gate_cache(trades, regime_rows, config, root, args.as_of))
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
