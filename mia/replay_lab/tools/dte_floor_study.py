"""T-597 paired replay of the index-option expiry floor (decision D-22). REPLAY ONLY: nothing here changes a live rule.

Question (expert panel, docs/reviews/2026-10/postsession-2026-10-09/expert-D19-D22.md §2.5): with the floor counted in
NSE trading sessions (``staged.index_min_sessions_to_expiry``), do 2, 3 or 5 sessions pay more NET of costs on the
staged index ideas (NIFTY, BANKNIFTY)?

    python -m replay_lab.tools.dte_floor_study --floors 2 3 5 --json out.json --markdown out.md

Method:
  * One arm per floor: the backtest engine itself (``replay_lab.backtest.engine.modelled_trades`` and
    ``real_option_trades``, staged families only) with ``staged.index_min_sessions_to_expiry`` overridden for the run.
    Everything else is config/ideas.yaml as committed. Same sessions, same signals, same labelling
    (validation.yaml horizon_sessions, stop_first), same costs (config/costs.yaml, 1 lot).
  * Paired: a trade is keyed by (layer, interval, symbol, session, side, ordinal). The ``moved`` rows are the keys
    whose contract expiry differs from the 2-session arm: the only trades a floor change can affect.
  * Control: the UNDERLYING outcome of each arm's own trades (entry = spot at activation, stop / T1 =
    ``stop_atr`` / ``target_atr[0]`` x ATR from that spot, the levels the premium targets are priced from), same
    horizon, stop_first, GROSS (no costs). If the underlying result is the same across arms, any premium difference
    is the vehicle (time to expiry), not a different signal.
  * Split: development / hold-out from config/validation.yaml (replay_lab.splits.chronological_split) per layer.

Layers are never mixed (docs/BACKTEST.md). MODELLED = Black-Scholes premiums at a realised-volatility proxy, constant
IV, calendar-time decay (it overstates weekend theta). REAL_OPTION = real Kite premiums of live contracts only.
Years without a verified holiday list (before 2026) count sessions by weekday only (market_schedule note).
"""
from __future__ import annotations

import argparse
import copy
import json
from concurrent.futures import ProcessPoolExecutor
from datetime import date, datetime, timedelta
from pathlib import Path

INDICES = ("NIFTY", "BANKNIFTY")


def _arm_params(floor: int) -> dict:
    from orchestrator.ideas.params import load_params
    params = copy.deepcopy(load_params())
    params["staged"]["index_min_sessions_to_expiry"] = int(floor)
    return params


def run_arm(job: tuple) -> list[dict]:
    """Trades of one (floor, layer, interval, underlying), each with its underlying control label."""
    floor, layer, interval, underlying = job
    from orchestrator.ideas.equity import daily_contexts
    from replay_lab.backtest import data_root, load_config
    from replay_lab.backtest import engine as bt
    from replay_lab.backtest.data import Cache, nse_symbol
    _unique_modelled_names(bt)
    config = load_config()
    cache = Cache(Path(data_root(config)), config)
    ctx = bt.Context(config, cache, _arm_params(floor))
    ctx.families = set(bt.STAGED.values())
    regime = lambda s: None  # noqa: E731
    trades = (bt.modelled_trades(ctx, underlying, interval, regime) if layer == "MODELLED"
              else bt.real_option_trades(ctx, underlying, regime))
    symbol = nse_symbol(underlying, config)
    step = 5 if (layer == "MODELLED" and interval == "5minute") else 1
    raw = cache.bars("5minute" if step == 5 else "minute", symbol)
    if step == 5:   # as engine.modelled_trades: sessions only in the 1-minute archive join as resampled 5-minute bars
        have = {b.session for b in raw}
        raw = sorted(raw + [b for b in bt.resample(cache.bars("minute", symbol), 5) if b.session not in have],
                     key=lambda b: b.ts)
    minute = bt.by_session(raw)
    sessions = sorted(minute)
    atr = {c.session: c.atr for c in daily_contexts(symbol, cache.daily(symbol))}
    prior = sorted(atr)
    staged = ctx.staged
    seen: dict[tuple, int] = {}
    out = []
    for t in trades:
        key = (layer, interval, underlying, t["session"], t["side"])
        seen[key] = seen.get(key, 0) + 1
        t = {k: t[k] for k in ("layer", "interval", "symbol", "family", "side", "session", "entry_at", "entry",
                               "stop", "t1", "lot_size", "contract", "expiry", "outcome", "net_rupees",
                               "gross_rupees", "cost_rupees", "risk_rupees", "reward_rupees")}
        t.update(floor=floor, ordinal=seen[key],
                 sessions_to_expiry=_sessions(date.fromisoformat(t["session"]), date.fromisoformat(t["expiry"])))
        t["underlying"] = _underlying_label(t, minute, step, sessions, atr, prior, staged, ctx, bt)
        out.append(t)
    return out


def _unique_modelled_names(bt) -> None:
    """Found by T-597: ``engine.modelled_contracts`` names a contract ``{root}{expiry:%y%b}{strike}{side}~MODEL``, so
    every weekly of one month shares a name. The engine then finds the contract by name (first match = the NEAREST
    expiry) and memoises premiums by name, so a floor that picks a later weekly of the same month is labelled on the
    nearer one. This study (only) adds the expiry day to the name, in this worker process; the engine fix is a
    separate ticket."""
    if getattr(bt.modelled_contracts, "_t597", False):
        return
    original = bt.modelled_contracts

    def named(*args, **kwargs):
        from dataclasses import replace
        out = []
        for c in original(*args, **kwargs):
            root, _, rest = c.tradingsymbol.partition("~")
            out.append(replace(c, tradingsymbol=f"{root}-{c.expiry:%d}~{rest}"))
        return out
    named._t597 = True
    bt.modelled_contracts = named


def _sessions(day: date, expiry: date) -> int:
    import market_schedule
    return market_schedule.trading_sessions_to_expiry(day, expiry)


def _underlying_label(t: dict, minute: dict, step: int, sessions: list, atr: dict, prior: list, staged: dict, ctx,
                      bt) -> dict:
    from replay_lab.outcomes import label_option_trade
    session = date.fromisoformat(t["session"])
    before = [s for s in prior if s < session]
    a = atr.get(before[-1]) if before else None
    at = datetime.fromisoformat(t["entry_at"])
    today = minute.get(session) or []
    known = [b for b in today if b.ts + timedelta(minutes=step) <= at]
    if not a or not known or session not in sessions:
        return {"outcome": None, "reason": "no underlying bars / ATR"}
    spot = known[-1].close
    window = bt.horizon_sessions(sessions, session, ctx.horizon)
    bars = [b for s in window for b in minute[s]]
    stop_d, t1_d = float(staged["stop_atr"]) * a, float(staged["target_atr"][0]) * a
    if t["side"] == "PE":     # a short underlying view, labelled long on reflected prices
        bars = bt.mirror_bars(bars, spot)
    label = label_option_trade(spot, spot - stop_d, [spot + t1_d], 1, bars, at, ctx.costs,
                               {"ambiguous_bar_rule": ctx.labelling.get("ambiguous_bar_rule", "stop_first"),
                                "bar_interval_minutes": step})
    return {"outcome": label["outcome"], "r": label.get("r_multiple"), "rr": round(t1_d / stop_d, 4)}


# ── summary ──────────────────────────────────────────────────────────────────────────────────────────────────

def _block(rows: list[dict]) -> dict:
    from replay_lab.baseline import block_from_trades, break_even_rate, wilson_interval
    if not rows:
        return {"n": 0}
    b = block_from_trades(rows)
    lots = [r["net_rupees"] for r in rows if r.get("net_rupees") is not None]
    nr = [r["net_rupees"] / r["risk_rupees"] for r in rows if r.get("risk_rupees")]
    u = [r["underlying"] for r in rows if (r.get("underlying") or {}).get("outcome")]
    uk = sum(x["outcome"] == "T1_BEFORE_STOP" for x in u)
    return {"n": b["n"], "hit_rate": b.get("rate"), "hit_ci": b.get("interval"),
            "break_even_after_costs": b.get("break_even_after_costs"),
            "net_per_lot": b.get("expectancy_rupees", {}).get("mean"),
            "net_per_lot_ci": b.get("expectancy_rupees", {}).get("ci"),
            "net_r": round(sum(nr) / len(nr), 3) if nr else None, "net_total": round(sum(lots), 0),
            "sufficient": b.get("sufficient"),
            "underlying": {"n": len(u), "hit_rate": round(uk / len(u), 4) if u else None,
                           "hit_ci": wilson_interval(uk, len(u)) if u else None,
                           "gross_r": round(sum(x["r"] for x in u) / len(u), 3) if u else None,
                           "no_skill": break_even_rate(u[0]["rr"]) if u else None}}


def _paired(arm: list[dict], base: list[dict]) -> dict:
    """Keys present in both arms whose expiry differs: net difference per lot (arm - base) with a session bootstrap."""
    from replay_lab.baseline import expectancy_interval
    key = lambda r: (r["layer"], r["interval"], r["symbol"], r["session"], r["side"], r["ordinal"])  # noqa: E731
    b = {key(r): r for r in base}
    a = {key(r): r for r in arm}
    both = [k for k in a if k in b]
    moved = [k for k in both if a[k]["expiry"] != b[k]["expiry"]]
    diffs = [a[k]["net_rupees"] - b[k]["net_rupees"] for k in moved]
    return {"paired": len(both), "moved": len(moved), "only_in_arm": len(set(a) - set(b)),
            "only_in_base": len(set(b) - set(a)),
            "moved_diff_per_lot": expectancy_interval(diffs, [k[3] for k in moved]) if diffs else {"n": 0},
            "moved_arm": _block([a[k] for k in moved]), "moved_base": _block([b[k] for k in moved])}


def summarise(rows: list[dict], floors: list[int]) -> dict:
    from replay_lab.splits import chronological_split
    out: dict = {}
    for cell in sorted({(r["layer"], r["interval"]) for r in rows}):
        cell_rows = [r for r in rows if (r["layer"], r["interval"]) == cell]
        _, hold = chronological_split(sorted({r["session"] for r in cell_rows}))
        hold = set(hold)
        name = f"{cell[0]} {cell[1]}"
        out[name] = {"sessions": len({r['session'] for r in cell_rows}), "holdout_sessions": len(hold),
                     "first": min(r["session"] for r in cell_rows), "last": max(r["session"] for r in cell_rows)}
        for part, keep in (("all", lambda r: True), ("holdout", lambda r: r["session"] in hold)):
            base = [r for r in cell_rows if r["floor"] == floors[0] and keep(r)]
            for f in floors:
                arm = [r for r in cell_rows if r["floor"] == f and keep(r)]
                entry = {"arm": _block(arm)}
                for sym in INDICES:
                    entry[sym] = _block([r for r in arm if r["symbol"] == sym])
                if f != floors[0]:
                    entry["vs_base"] = _paired(arm, base)
                out[name][f"{part} floor {f}"] = entry
    return out


def _fmt(x, pct=False, money=False):
    if x is None:
        return "-"
    if pct:
        return f"{100 * x:.1f} %"
    if money:
        return f"{x:,.0f}"
    return f"{x}"


def markdown(summary: dict, floors: list[int]) -> str:
    lines = []
    for cell, data in summary.items():
        lines.append(f"### {cell} ({data['first']} .. {data['last']}, {data['sessions']} sessions, "
                     f"hold-out {data['holdout_sessions']})\n")
        lines.append("| Part | Floor | Symbol | n | T1 rate (95 % CI) | Break-even after costs | Net Rs/lot (95 % CI) | "
                     "Net R | Underlying n | Underlying T1 rate (no-skill) | Underlying gross R |")
        lines.append("|---|---|---|---|---|---|---|---|---|---|---|")
        for part in ("all", "holdout"):
            for f in floors:
                e = data[f"{part} floor {f}"]
                for sym in ("arm",) + INDICES:
                    b = e[sym]
                    if not b.get("n"):
                        lines.append(f"| {part} | {f} | {'both' if sym == 'arm' else sym} | 0 | - | - | - | - | - | - | - |")
                        continue
                    u = b["underlying"]
                    ci = b.get("hit_ci") or [None, None]
                    eci = b.get("net_per_lot_ci") or [None, None]
                    uci = u.get("hit_ci") or [None, None]
                    lines.append(
                        f"| {part} | {f} | {'both' if sym == 'arm' else sym} | {b['n']} | {_fmt(b['hit_rate'], True)} "
                        f"({_fmt(ci[0], True)}-{_fmt(ci[1], True)}) | {_fmt(b['break_even_after_costs'], True)} | "
                        f"{_fmt(b['net_per_lot'], money=True)} ({_fmt(eci[0], money=True)} to "
                        f"{_fmt(eci[1], money=True)}) | {_fmt(b['net_r'])} | {u['n']} | {_fmt(u['hit_rate'], True)} "
                        f"({_fmt(uci[0], True)}-{_fmt(uci[1], True)}; {_fmt(u['no_skill'], True)}) | {_fmt(u['gross_r'])} |")
        lines.append("")
        lines.append(f"Paired against floor {floors[0]} (trades whose expiry the floor changed):\n")
        lines.append("| Part | Floor | Paired keys | Moved | Net Rs/lot on moved: arm | base | Diff per lot (95 % CI) |")
        lines.append("|---|---|---|---|---|---|---|")
        for part in ("all", "holdout"):
            for f in floors[1:]:
                p = data[f"{part} floor {f}"]["vs_base"]
                d = p["moved_diff_per_lot"]
                dci = d.get("ci") or [None, None]
                lines.append(f"| {part} | {f} | {p['paired']} | {p['moved']} | "
                             f"{_fmt(p['moved_arm'].get('net_per_lot'), money=True)} | "
                             f"{_fmt(p['moved_base'].get('net_per_lot'), money=True)} | "
                             f"{_fmt(d.get('mean'), money=True)} ({_fmt(dci[0], money=True)} to {_fmt(dci[1], money=True)}) |")
        lines.append("")
    return "\n".join(lines)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--floors", type=int, nargs="+", default=[2, 3, 5])
    ap.add_argument("--cells", nargs="+", default=["MODELLED:minute", "MODELLED:5minute", "REAL_OPTION:minute"])
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--json", type=Path)
    ap.add_argument("--markdown", type=Path)
    ap.add_argument("--trades", type=Path, help="write every trade row (JSON lines)")
    args = ap.parse_args()
    jobs = [(f, *cell.split(":"), u) for f in args.floors for cell in args.cells for u in INDICES]
    rows: list[dict] = []
    with ProcessPoolExecutor(max_workers=args.workers) as pool:
        for got in pool.map(run_arm, jobs):
            rows += got
    if args.trades:
        args.trades.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    summary = summarise(rows, args.floors)
    if args.json:
        args.json.write_text(json.dumps(summary, indent=1), encoding="utf-8")
    text = markdown(summary, args.floors)
    if args.markdown:
        args.markdown.write_text(text, encoding="utf-8")
    print(text)


if __name__ == "__main__":
    main()
