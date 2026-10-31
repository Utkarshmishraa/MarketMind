"""Exit and entry-timing experiments on the staged replay (T-185, T-186). Read-only: no inbox or database writes.

Runs the staged engine (backtest/staged_replay.run) over cached 1-minute data once per variant; each variant
changes one setting from the baseline (every variant off, ambiguous bars counted as stops) and prints trades,
T1-before-stop rate, premium P&L per lot, worst trade and ambiguous bars.

    python -m backtest.tools.exit_experiments --sessions 2026-09-29 2026-09-30 2026-10-01
    python -m backtest.tools.exit_experiments --sessions 2026-09-30 --symbols "NIFTY 50" AXISBANK --budget

Option histories come from the replay cache only; --fetch allows the existing read-only Kite helper to fill gaps
for the requested sessions (never during market hours).
"""
from __future__ import annotations

import argparse
import copy
import json
from datetime import date, datetime, time, timedelta
from pathlib import Path

from shared.contracts.event_kinds import TERMINAL_EVENT_KINDS
from shared.data_dirs import BACKTEST_DATA_DIR, under   # T-2519: the one list of the data folders
from ideas.ideas.params import load_params
from ideas.ideas.series import IST

DEPLOYED_DATA = under(Path("/opt/marketmind/mia"), BACKTEST_DATA_DIR)   # the WSL deployed checkout

# name → dotted overrides of the staged parameter block, applied on top of BASELINE
BASELINE = {"ambiguous_bar_rule": "stop_first", "exits.trailing.mode": "off", "exits.stop_to_cost.enabled": False,
            "exits.time_stop.enabled": False, "exits.underlying_invalidation.enabled": False,
            "entry_timing.retest.enabled": False, "entry_timing.approaching.enabled": False}
VARIANTS = {
    "baseline (stop_first)": {},
    "ambiguous open_heuristic": {"ambiguous_bar_rule": "open_heuristic"},
    "trail step0.5 lock1.0": {"exits.trailing.mode": "apply", "exits.trailing.step_r": 0.5,
                              "exits.trailing.lock_r": 1.0},
    "trail step0.5 lock0.75": {"exits.trailing.mode": "apply", "exits.trailing.step_r": 0.5,
                               "exits.trailing.lock_r": 0.75},
    "trail step0.25 lock0.5": {"exits.trailing.mode": "apply", "exits.trailing.step_r": 0.25,
                               "exits.trailing.lock_r": 0.5},
    "stop-to-cost 0.5R": {"exits.stop_to_cost.enabled": True, "exits.stop_to_cost.after_r": 0.5},
    "stop-to-cost 0.75R": {"exits.stop_to_cost.enabled": True, "exits.stop_to_cost.after_r": 0.75},
    "time stop 30m": {"exits.time_stop.enabled": True, "exits.time_stop.minutes": 30},
    "time stop 60m": {"exits.time_stop.enabled": True, "exits.time_stop.minutes": 60},
    "underlying invalidation": {"exits.underlying_invalidation.enabled": True},
    "retest entry": {"entry_timing.retest.enabled": True},
    "approaching notices": {"entry_timing.approaching.enabled": True},
}


def apply_overrides(params: dict, overrides: dict) -> dict:
    out = copy.deepcopy(params)
    for dotted, value in {**BASELINE, **overrides}.items():
        node, *path = dotted.split(".")
        if not path:
            out[node] = value
            continue
        target = out.setdefault(node, {})
        for key in path[:-1]:
            target = target.setdefault(key, {})
        target[path[-1]] = value
    return out


def use_data_dir(data: Path) -> None:
    """Point the staged replay loaders and the contract catalogue at `data` (the deployed cache by default)."""
    from backtest import staged_replay
    from backtest.tools import catalogue
    staged_replay.DATA, staged_replay.HISTORY = data, data / "history"
    staged_replay.UNIVERSE = data / "universe"
    staged_replay.OPTION_MINUTES = data / "universe" / "options_minute"
    catalogue.CATALOGUE_DIR = data / "catalogue"
    catalogue._by_underlying.cache_clear()


def trade_rows(ideas, options) -> list[dict]:
    """One row per activated idea: exit (or last cached premium if still open), P&L per lot and partial bookings."""
    rows = []
    for idea in ideas:
        if not any(e.type == "ACTIVATED" for e in idea.events):
            continue
        lot = idea.contract["lot_size"]
        closing = next((e for e in idea.events if e.type in TERMINAL_EVENT_KINDS
                        or (e.type.startswith("TARGET_") and e.detail.get("final"))), None)
        if closing is not None:
            exit_price, outcome = closing.price, closing.detail.get("reason") or closing.type
        else:
            series = options.memory.get(idea.contract["tradingsymbol"]) or []
            exit_price, outcome = (series[-1].close if series else idea.entry), "OPEN (marked at last bar)"
        hits = [e.price for e in idea.events if e.type.startswith("TARGET_") and e.type != "TARGET_HIT"]
        share = 1 / len(idea.targets)
        booked = hits if (closing is None or not closing.detail.get("final")) else hits[:-1]
        scaled = sum(share * (h - idea.entry) for h in booked) + (1 - share * len(booked)) * (exit_price - idea.entry)
        rows.append({"idea": idea.idea_id, "symbol": idea.symbol, "contract": idea.contract["label"],
                     "session": idea.opened_session.isoformat(), "entry": idea.entry, "exit": exit_price,
                     "outcome": outcome, "t1": any(e.type == "TARGET_1_HIT" for e in idea.events),
                     "pnl_lot": round((exit_price - idea.entry) * lot, 2), "pnl_scaled_lot": round(scaled * lot, 2),
                     "trail_notices": sum(e.type == "STOP_TRAILED" for e in idea.events),
                     "ambiguous": idea.ambiguous_bars})
    return rows


def summarise(name: str, ideas, rows: list[dict]) -> dict:
    trades = len(rows)
    pnl = [r["pnl_lot"] for r in rows]
    worst = min(rows, key=lambda r: r["pnl_lot"], default=None)
    return {"variant": name, "trades": trades,
            "t1_before_stop_pct": round(100 * sum(r["t1"] for r in rows) / trades, 1) if trades else None,
            "avg_pnl_lot": round(sum(pnl) / trades) if trades else None, "total_pnl_lot": round(sum(pnl)),
            "total_scaled_lot": round(sum(r["pnl_scaled_lot"] for r in rows)),
            "worst": f"{worst['pnl_lot']:,.0f} {worst['symbol']}" if worst else "-",
            "ambiguous_bars": sum(i.ambiguous_bars for i in ideas),
            "trail_notices": sum(r["trail_notices"] for r in rows),
            "approaching": sum(e.type == "APPROACHING" for i in ideas for e in i.events),
            "open": sum(r["outcome"].startswith("OPEN") for r in rows)}


def budget_filter(ideas, params: dict, data: Path) -> list:
    from ideas.ideas.policy import apply_staged_budget
    path = data / "catalogue" / "nifty_total_market.json"
    sectors = ({r["symbol"]: r["industry"] for r in json.loads(path.read_text(encoding="utf-8"))["rows"]}
               if path.exists() else {})
    apply_staged_budget(ideas, params, sectors)
    return [i for i in ideas if any(e.type == "ACTIVATED" and e.event_id not in i.silent_events for e in i.events)]


def print_table(results: list[dict]) -> None:
    columns = [("variant", 26), ("trades", 6), ("t1_before_stop_pct", 8), ("avg_pnl_lot", 9), ("total_pnl_lot", 10),
               ("total_scaled_lot", 10), ("worst", 20), ("ambiguous_bars", 5), ("trail_notices", 6),
               ("approaching", 6), ("open", 4)]
    heads = {"t1_before_stop_pct": "T1%", "avg_pnl_lot": "avg/lot", "total_pnl_lot": "total/lot",
             "total_scaled_lot": "scaled/lot", "ambiguous_bars": "ambig", "trail_notices": "trails",
             "approaching": "approach"}
    print(" ".join(f"{heads.get(c, c):>{w}}" if c != "variant" else f"{c:<{w}}" for c, w in columns))
    for row in results:
        print(" ".join(f"{str(row[c] if row[c] is not None else '-'):>{w}}" if c != "variant"
                       else f"{row[c]:<{w}}" for c, w in columns))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--sessions", nargs="+", required=True)
    parser.add_argument("--symbols", nargs="*", help="default: NIFTY 50 + every cached F&O underlying")
    parser.add_argument("--data", type=Path, help="replay data directory (default: repo cache, else deployed cache)")
    parser.add_argument("--variants", nargs="*", help=f"subset of: {', '.join(VARIANTS)}")
    parser.add_argument("--budget", action="store_true", help="only ideas the notification budget would send")
    parser.add_argument("--fetch", action="store_true", help="allow read-only Kite fetches of missing option minutes")
    parser.add_argument("--trades", action="store_true", help="also print every trade per variant")
    parser.add_argument("--json", type=Path, help="write the results and trades to this file")
    args = parser.parse_args()
    if args.fetch and time(9, 0) <= datetime.now(IST).time() <= time(15, 45):
        raise SystemExit("--fetch is refused during market hours (09:00–15:45 IST)")
    from backtest import staged_replay
    data = args.data or (staged_replay.DATA if (staged_replay.DATA / "universe" / "minute").exists() else DEPLOYED_DATA)
    use_data_dir(data)
    from backtest.tools.catalogue import option_underlyings
    sessions = [date.fromisoformat(s) for s in args.sessions]
    symbols = args.symbols or (["NIFTY 50"] + sorted(p.stem for p in (data / "universe" / "minute").glob("*.json")
                                                     if p.stem in option_underlyings()))
    options = staged_replay.OptionMinutes(min(sessions), max(sessions) + timedelta(days=1), fetch=args.fetch)
    params = load_params()
    results, trades = [], {}
    for name in args.variants or VARIANTS:
        staged = apply_overrides(params["staged"], VARIANTS[name])
        ideas, _ = staged_replay.run(sessions, symbols, staged, options)
        if args.budget:
            ideas = budget_filter(ideas, params, data)
        rows = trade_rows(ideas, options)
        results.append(summarise(name, ideas, rows))
        trades[name] = rows
    print(f"data {data} · sessions {', '.join(args.sessions)} · {len(symbols)} symbols · "
          f"config {params['config_version']} · option histories cached {len(options.memory)}"
          f" (empty {sum(not v for v in options.memory.values())}, fetched {options.fetched})"
          + (" · budget-selected only" if args.budget else ""))
    print("P&L is premium points × lot size, before costs; 'scaled' books an equal share at each target hit;"
          " open trades are marked at the last cached bar.")
    print_table(results)
    if args.trades:
        for name, rows in trades.items():
            print(f"\n{name}")
            for r in rows:
                print(f"  {r['session']} {r['contract']:<28} {r['entry']:>8} → {r['exit']:>8} {r['outcome']:<26}"
                      f" {r['pnl_lot']:>10,.0f}  T1={'y' if r['t1'] else 'n'} trails={r['trail_notices']}")
    if args.json:
        args.json.write_text(json.dumps({"results": results, "trades": trades}, indent=1, default=str),
                             encoding="utf-8")


if __name__ == "__main__":
    main()
