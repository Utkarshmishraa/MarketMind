"""T-4333 (owner 21 Nov 2026: "run the qualified list ONE FINAL TIME against the only data we hold with real option-chain / price detail ... real recorded
prices, not model prices"): the My strategy rows of the qualified list priced on OUR recorded 1-minute option bars, and the live idea types' recorded-price
record against their modelled one on the same trades. RESEARCH ONLY: nothing here approves, sizes, alerts or places anything.

    python -m backtest.tools.real_price_final_run run --data <data root copy> --list <qualified list file> --out <result.json>

What is priced, and how (written before the run; ``t4333_qualified_list_preregistration.json`` froze WHO, this file froze HOW):
* the entries are the live rule's own signals on the recorded sessions (``my_strategy_rules.live_signals``: the signal candle's close, the plan's exit instant),
  on the underlying's bars, from 15 Oct 2026 (the first recorded option session) to the last session held;
* the option is the one actually recorded that day: the earliest recorded expiry at least the strategy's own minimum days out (monthly: the month's last
  recorded one), the strike nearest the signal close, calls for a long signal and puts for a short one; a signal with no recorded contract or no bar in time
  is counted as "not priced", never filled with a model price;
* the entry is the first recorded bar at or after the signal candle's close, at that bar's open plus the contract's MEASURED half-spread that day
  (``live_sessions`` quotes; the friction table when the day has none) plus the model's slippage ticks; the exit is the first recorded bar at or after the plan's
  exit instant, at its open minus the half-spread and the slippage; charges are ``option_charges.round_trip``;
* no tuning, no choice made after a result: this tool has no parameter that changes a figure (a change is a new pre-registration, and a spent run).
Readable means at least ``READABLE_N`` priced trades; below it every figure is a check against the model, never a verdict. Confidence intervals are the 95
percent bootstrap over trades.
"""
from __future__ import annotations

import argparse
import json
import math
import random
from datetime import date, datetime, timedelta
from pathlib import Path

from backtest.research import execution as ex
from backtest.research import real_chain as rc
from shared.session import IST

LABEL = ("RESEARCH / REAL_OPTION: our recorded option bars (Oct to Nov 2026 sessions, one rising market), the measured spread and exact charges. "
         "A check of the claims and of the model on very few trades, never a verdict.")
READABLE_N = 30
CAPITALS = (100_000, 200_000, 300_000, 500_000)
FIRST_SESSION = rc.FIRST_SESSION
BOOT_REPS, BOOT_SEED = 4000, 20261121


def boot(values: list[float]) -> dict:
    n = len(values)
    if n == 0:
        return {"n": 0}
    rng = random.Random(BOOT_SEED)
    means = sorted(sum(values[rng.randrange(n)] for _ in range(n)) / n for _ in range(BOOT_REPS))
    return {"n": n, "mean": round(sum(values) / n, 4), "lo": round(means[int(.025 * BOOT_REPS)], 4), "hi": round(means[int(.975 * BOOT_REPS) - 1], 4)}


def choose(index: list[dict], root: str, side: str, session: date, spot: float, min_days: int, monthly: bool = False) -> dict | None:
    """The recorded contract a signal buys: the earliest recorded expiry at least ``min_days`` out (monthly: the last recorded expiry of that calendar
    month), the strike nearest ``spot``; None when nothing recorded fits (never a model contract)."""
    rows = [r for r in index if r["underlying"] == root and r["side"] == side and r["first"] <= session.isoformat() <= r["last"]
            and date.fromisoformat(r["expiry"]) >= session + timedelta(days=min_days)]
    if not rows:
        return None
    expiries = sorted({r["expiry"] for r in rows})
    pick = expiries[0]
    if monthly:
        first = date.fromisoformat(expiries[0])
        same = [e for e in expiries if e[:7] == first.isoformat()[:7]]
        pick = same[-1]
    pool = [r for r in rows if r["expiry"] == pick]
    return min(pool, key=lambda r: abs(float(r["strike"]) - spot))


def price_trade(contract: dict, entry_epoch: float, exit_epoch: float, half: float | None) -> dict | None:
    """One recorded round trip: buy at the first bar at or after ``entry_epoch`` (ask side), sell at the first bar at or after ``exit_epoch`` (bid side)."""
    from option_charges import round_trip
    i = rc.start_index(contract, entry_epoch)
    if i is None or contract["o"][i] <= 0:
        return None
    from bisect import bisect_left
    j = bisect_left(contract["t"], exit_epoch)
    if j >= len(contract["t"]) or j <= i or contract["t"][j] - exit_epoch > 300.0:
        return None
    at = datetime.fromtimestamp(contract["t"][i], tz=IST)
    if half is None:
        half = rc.half_spread(contract["underlying"], contract["o"][i], at)
    if half is None:
        return None
    slip = ex.MODELS["base"].slip_ticks * rc.TICK
    entry = contract["o"][i] * (1 + half) + slip
    exit_ = max(contract["o"][j] * (1 - half) - slip, rc.TICK)
    lot = float(contract["lot"])
    charges = round_trip(entry, exit_, lot, rc.costs_on(at.date()), None, contract["name"])
    if charges is None:
        return None
    gross = (exit_ - entry) * lot
    net = gross - charges
    return {"contract": contract["name"], "session": at.date().isoformat(), "entry_at": at.isoformat(), "exit_at": datetime.fromtimestamp(contract["t"][j], tz=IST).isoformat(),
            "entry": round(entry, 2), "exit": round(exit_, 2), "lot": int(lot), "outlay": round(entry * lot, 2), "gross": round(gross, 2), "charges": round(charges, 2),
            "net": round(net, 2), "ret_on_premium_pct": round(100 * net / (entry * lot), 3), "half_spread": round(half, 5)}


def drawdown(nets: list[float]) -> float:
    peak = cum = worst = 0.0
    for v in nets:
        cum += v
        peak = max(peak, cum)
        worst = min(worst, cum - peak)
    return round(-worst, 2)


def capital_table(trades: list[dict]) -> dict:
    """Capital scenarios with REAL lots: one lot per signal (the recorded contract's own lot). A scenario is NOT FEASIBLE when the premium of the largest
    lot, or the premium of the trades open together at the busiest moment, does not fit the capital."""
    spans = sorted(((t["entry_at"], t["exit_at"], t["outlay"]) for t in trades))
    peak = 0.0
    for k, (s, _e, _o) in enumerate(spans):
        peak = max(peak, sum(o for (s2, e2, o) in spans if s2 <= s < e2))
    biggest = max((t["outlay"] for t in trades), default=0.0)
    nets = [t["net"] for t in sorted(trades, key=lambda t: t["entry_at"])]
    out = {}
    for cap in CAPITALS:
        feasible = bool(trades) and biggest <= cap and peak <= cap
        row = {"capital": cap, "feasible": feasible, "largest_lot_premium": round(biggest), "busiest_open_premium": round(peak)}
        if feasible:
            row.update(final_equity=round(cap + sum(nets)), net=round(sum(nets)), max_drawdown=drawdown(nets), max_drawdown_pct_of_capital=round(100 * drawdown(nets) / cap, 2))
        else:
            row["why"] = ("no priced trade" if not trades else f"NOT FEASIBLE: a lot or the open lots together need Rs {round(max(biggest, peak)):,}")
        out[str(cap)] = row
    return out


def summarise(trades: list[dict]) -> dict:
    ordered = sorted(trades, key=lambda t: t["entry_at"])
    nets = [t["net"] for t in ordered]
    n = len(nets)
    wins = [v for v in nets if v > 0]
    losses = [-v for v in nets if v < 0]
    out = {"n": n, "readable": n >= READABLE_N, "win_pct": round(100 * len(wins) / n, 1) if n else None, "net_total": round(sum(nets), 2),
           "net_per_lot": boot(nets), "ret_on_premium_pct": boot([t["ret_on_premium_pct"] for t in ordered]),
           "profit_factor": round(sum(wins) / sum(losses), 2) if losses and wins else None, "max_drawdown": drawdown(nets) if n else None,
           "capital": capital_table(ordered)}
    if n >= 20:
        from backtest.research import edge_risk as er
        r = [t["ret_on_premium_pct"] / 100.0 for t in ordered]
        out["risk"] = er.risk_block(r, unit="return on premium", net_rupees=nets, groups=[t["session"] for t in ordered], risk_fraction=0.01, seed=er.SEED)
    else:
        out["risk"] = {"state": "TOO_FEW_TRADES", "words": f"{n} priced trades: fewer than 20, no Monte Carlo, Kelly or ruin figure is shown"}
    return out


def family_comparison(trades: list[dict]) -> dict:
    """The live idea types' recorded-price trades against their modelled twins (same family, side, name, session and entry minute): how much of the
    modelled result survives real prices, on the trades that have both."""
    by: dict[tuple, dict] = {}
    for t in trades:
        if t.get("family") and t.get("net_rupees") is not None and t.get("interval") == "minute":
            by.setdefault((t["family"], t.get("side"), t.get("symbol"), t.get("session"), str(t.get("entry_at"))[:16]), {})[t.get("layer")] = t
    fam: dict[tuple, list] = {}
    for key, layers in by.items():
        if "REAL_OPTION" in layers and "MODELLED" in layers:
            fam.setdefault((key[0], key[1]), []).append((layers["MODELLED"]["net_rupees"], layers["REAL_OPTION"]["net_rupees"]))
    allreal: dict[tuple, list] = {}
    for t in trades:
        if t.get("layer") == "REAL_OPTION" and t.get("net_rupees") is not None:
            allreal.setdefault((t["family"], t.get("side")), []).append(float(t["net_rupees"]))
    out = {}
    for (family, side), pairs in sorted(fam.items()):
        m, r = [a for a, _ in pairs], [b for _, b in pairs]
        out[f"{family}|{side}"] = {"matched_trades": len(pairs), "modelled_mean_net": round(sum(m) / len(m), 1), "real_mean_net": round(sum(r) / len(r), 1),
                                   "real_minus_modelled": boot([b - a for a, b in pairs]), "share_of_model_edge_kept": None if sum(m) <= 0 else round(sum(r) / sum(m), 3),
                                   "real_win_pct": round(100 * sum(1 for v in r if v > 0) / len(r), 1), "modelled_win_pct": round(100 * sum(1 for v in m if v > 0) / len(m), 1),
                                   "readable": len(pairs) >= READABLE_N}
    for key, v in sorted(allreal.items()):
        out.setdefault(f"{key[0]}|{key[1]}", {})["all_recorded_price_trades"] = {"n": len(v), "net": boot(v), "readable": len(v) >= READABLE_N}
    return out


def run_my_rows(data, entries: list[dict], index: list[dict], last: date) -> dict:
    """The My strategy rows of the list on the recorded sessions (needs the replay data root: bars of the underlyings)."""
    from backtest import research_rules as rr
    from backtest.tools import my_strategy_rules as msr
    registry = {r["name"]: r for r in rr.load_registry()["rules"]}
    out = {}
    measured: dict[date, dict] = {}
    for e in entries:
        name = e["key"].split("|")[0]
        row = registry.get(name)
        if row is None or row["detector"].split(":")[0] not in ("backtest.tools.my_strategy_rules", "backtest.tools.my_strategy_neighbours", "backtest.tools.my_late_day_rule"):
            continue
        settings, strategy = msr.strategy_of(row["params"]["my_strategy"])
        priced, skipped, signals = [], {"no recorded contract": 0, "no bar in time or no exit bar": 0, "plan still open": 0}, 0
        for symbol in rr.rule_symbols(row, data):
            inp = rr.forward_input({**row, "registered": FIRST_SESSION - timedelta(days=1)}, data, symbol, last)
            if inp is None:
                continue
            exits = msr.exit_series(strategy.config["hold"]["horizon"], inp.intraday, msr._route_params(), inp.bar_minutes)
            root = msr.root_of(inp.symbol)
            is_index = msr.index_root(inp.symbol) is not None
            for day, at, signal, ev in msr.live_signals(inp, settings, strategy, exits, keep_exit=True):
                if day < FIRST_SESSION:
                    continue
                signals += 1
                if ev.get("exit_at") is None:
                    skipped["plan still open"] += 1
                    continue
                side = "CE" if ev["side"] > 0 else "PE"
                c = choose(index, root, side, day, float(ev["entry_price"] or signal.get("trigger_close")), strategy.min_days_to_expiry or (1 if is_index else 5),
                           strategy.contract == "monthly")
                if c is None:
                    skipped["no recorded contract"] += 1
                    continue
                contract = rc.read_contract(data.root if hasattr(data, "root") else data, c["name"])
                if contract is None:
                    skipped["no recorded contract"] += 1
                    continue
                if day not in measured:
                    measured[day] = rc.measured_halves(data.root if hasattr(data, "root") else data, day)
                got = price_trade(contract, at.timestamp(), ev["exit_at"].timestamp(), measured[day].get(c["name"]))
                if got is None:
                    skipped["no bar in time or no exit bar"] += 1
                    continue
                priced.append({**got, "side": side, "underlying_gross_pct": ev["gross_pct"], "plan_outcome": ev["outcome"]})
        out[e["key"]] = {"signals_on_recorded_sessions": signals, "priced": len(priced), "not_priced": skipped, "summary": summarise(priced),
                         "underlying_gross_pct_same_trades": boot([t["underlying_gross_pct"] for t in priced if t["underlying_gross_pct"] is not None]), "trades": priced}
    return out


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("action", choices=["run"])
    p.add_argument("--data", required=True)
    p.add_argument("--list", required=True, dest="qlist")
    p.add_argument("--out", required=True)
    p.add_argument("--last", default=None, help="the last recorded session (default: the last live_sessions folder)")
    a = p.parse_args(argv)
    root = Path(a.data)
    qlist = json.loads(Path(a.qlist).read_text(encoding="utf-8"))
    sessions = sorted(d.name for d in (root / "live_sessions").iterdir() if d.is_dir())
    last = date.fromisoformat(a.last or sessions[-1])
    import gzip
    trades = [json.loads(line) for line in gzip.open(root / "backtest" / "trades.jsonl.gz", "rt", encoding="utf-8")]
    index = rc.index_of(root)
    from backtest import research_rules as rr
    data = rr.Data.load(root)
    data.root = root
    res = {"label": LABEL, "recorded_sessions": {"first": sessions[0], "last": last.isoformat(), "count": len(sessions)}, "qualified_list": a.qlist,
           "families_real_vs_model": family_comparison(trades), "my_strategies": run_my_rows(data, qlist["entries"], index, last),
           "not_priced_here": {"reason": ("Rules on daily bars (the oscillator and RSI / MACD lines) and the opening-range lines need the NSE end-of-day real chain "
                                          "(fo_eod daily closes) or entry times their detectors do not keep: a separate daily run, not done in this one")}}
    Path(a.out).write_text(json.dumps(res, indent=1, default=str), encoding="utf-8")
    print(json.dumps({k: {"priced": v["priced"], "signals": v["signals_on_recorded_sessions"]} for k, v in res["my_strategies"].items()}, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
