"""Backtest evidence CLI (T-190). Read-only Kite use; nothing here places orders or approves trades.

    python -m replay_lab.backtest.cli fetch [--symbols RELIANCE NIFTY] [--only day 5minute minute options]
    python -m replay_lab.backtest.cli run [--symbols ...] [--intervals 5minute minute] [--layers REAL_OPTION MODELLED]
    python -m replay_lab.backtest.cli report [--symbol RELIANCE]
    python -m replay_lab.backtest.cli lookup RELIANCE STAGED_BREAKOUT CE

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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    f = sub.add_parser("fetch", help="incremental Kite historical fetch (blackout + rate limit enforced)")
    f.add_argument("--symbols", nargs="*")
    f.add_argument("--only", nargs="*", choices=["day", "5minute", "minute", "options"])
    r = sub.add_parser("run", help="replay the idea families and write trades + statistics")
    r.add_argument("--symbols", nargs="*")
    r.add_argument("--intervals", nargs="*", choices=["5minute", "minute"])
    r.add_argument("--layers", nargs="*", choices=["REAL_OPTION", "MODELLED"])
    p = sub.add_parser("report", help="print the stored statistics")
    p.add_argument("--symbol")
    q = sub.add_parser("lookup", help="what the approval card shows for one idea")
    q.add_argument("symbol")
    q.add_argument("family")
    q.add_argument("side", choices=["CE", "PE"])
    args = parser.parse_args(argv)
    config = load_config()

    if args.command == "fetch":
        from market_observability.client import configure
        from replay_lab.backtest.data import fetch
        telemetry = configure("BACKTEST")
        try:
            summary = asyncio.run(fetch(config, _root(config), args.symbols, args.only))
        finally:
            telemetry.close()
        print(json.dumps(summary, indent=1))
        return 2 if summary.get("status") == "SESSION_EXPIRED" else 0

    if args.command == "run":
        from orchestrator.ideas.params import load_params
        from replay_lab.backtest import engine, stats
        from replay_lab.outcomes import load_costs
        from replay_lab.splits import load_validation
        root = _root(config)
        started = clock.monotonic()
        trades = engine.run(config, root, args.symbols, args.intervals, args.layers,
                            progress=lambda line: print(line, flush=True))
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
