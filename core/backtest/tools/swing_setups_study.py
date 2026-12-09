"""Swing trades (owner 9 Dec 2026): the multi-day holds the owner does by hand, tested on the stored DAY bars. RESEARCH ONLY, EXPLORATORY, paper, not advice:
no Kite; read-only; nothing here changes a live rule. Development sessions only (``ema_cross_timeframes_study.development_bars``): the S2 holdout and its
embargo are cut before any bar is read, so nothing spends a holdout.

It reuses the T-3229 day-bar walk (``trend_pullback_study.simulate``: next open entry, stop first, fixed hold or Chandelier) and the dated futures charges
(``tomorrow_watchlist_stretch_study.fee_pct``); only the entry signals are new. A short is the same call on mirrored (negated) prices.

Setups (day bars; the signal is read at a close, the entry is the next open, the stop is 1.5 ATR(14) away):
  pullback      uptrend (EMA20 over EMA50, close over EMA50), a low at or under EMA20 in the last 5 sessions, then a close above the previous high
  ema_cross     EMA9 crosses EMA20
  break20       a close beyond the 20-session high (levels method, plain version: the prior 20-session extreme is the level)
Plans: hold 2 and hold 3 sessions (the owner's weekly and monthly holds), hold 5, and ride (Chandelier 3 ATR, no time limit; the trader's long swing).
Control: the same stock or index entered on every 5th session with the same plan and stop, the same side ("just being in the market"), and buy and hold over
the development span.

Figures are REPLAY of stored day bars on the UNDERLYING (index and stock FUTURES-like, charges of the entry date's futures schedule, one round trip, no
slippage line, no rollover, no margin cost). They are NOT option premiums. The stock universe is today's F&O list: survivorship is in every stock figure.

    python -m backtest.tools.swing_setups_study --data <after-close copy; omit to read the container's own data> --out <json> --txt <txt>
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np

from backtest.tools import trend_pullback_study as tp
from shared.contracts import indicators as ind

LABEL = ("REPLAY of stored day bars, development sessions only (holdout not read), EXPLORATORY, paper, not advice. UNDERLYING futures-like moves after the "
         "dated futures charges, not option premiums. Stocks are today's F&O list (survivorship). Every value is a PARAMETER UNDER TEST.")
SETUPS = ("pullback", "ema_cross", "break20")
PLANS = ("hold 2", "hold 3", "hold 5", "ride")
STOP_ATR, CHANDELIER, EVERY_NTH, MIN_BARS = 1.5, 3.0, 5, 300
NOTIONAL = 1_500_000.0


def _ema(c: np.ndarray, n: int) -> np.ndarray:
    return tp._floats(ind.ema(list(c), n))


def signal_days(o, h, l, c, setup: str) -> list[int]:
    """Session indexes whose CLOSE gives the long signal (mirror the prices for a short). Pure: bar t reads bars up to t only."""
    n = len(c)
    e9, e20, e50 = _ema(c, 9), _ema(c, 20), _ema(c, 50)
    out = []
    for t in range(55, n - 1):
        if setup == "ema_cross":
            ok = e9[t] > e20[t] and e9[t - 1] <= e20[t - 1]
        elif setup == "break20":
            ok = c[t] > h[t - 20:t].max()
        else:
            ok = (e20[t] > e50[t] and c[t] > e50[t] and (l[t - 4:t + 1] <= e20[t - 4:t + 1]).any() and c[t] > h[t - 1] and c[t] > e20[t])
        if ok:
            out.append(t)
    return out


def trades_of(o, h, l, c, atr, days, days_ix: list[int], plan: str, fee) -> list[dict]:
    """One position at a time; long convention (the caller mirrors). ``fee(day)`` = the round trip's % of the notional."""
    rows, free = [], -1
    for t in days_ix:
        e = t + 1
        if e <= free or not np.isfinite(atr[t]):
            continue
        entry = o[e]
        stop = entry - STOP_ATR * atr[t]
        got = tp.simulate(o, h, l, c, atr, e, stop, "chandelier" if plan == "ride" else plan, t, CHANDELIER)
        if got is None:
            continue
        x, px, reason = got
        free = x
        risk = (entry - stop) / abs(entry) * 100
        net = (px - entry) / abs(entry) * 100 - fee(days[e])
        rows.append({"net_pct": net, "net_r": net / risk if risk > 0 else 0.0, "entry": days[e], "exit": days[x], "held": x - e + 1, "reason": reason})
    return rows


def stats(rows: list[dict]) -> dict:
    """Trades, win rate, average win / loss (% of the notional), profit factor, mean, max drawdown of the running sum in date order, clustered t."""
    if not rows:
        return {"n": 0}
    y = np.array([r["net_pct"] for r in rows])
    win, lose = y[y > 0], y[y <= 0]
    order = sorted(range(len(rows)), key=lambda i: rows[i]["exit"])
    curve = np.cumsum(y[order])
    dd = float((np.maximum.accumulate(np.concatenate([[0.0], curve]))[1:] - curve).max())
    half = len(rows) // 2
    pf = lambda v: round(float(v[v > 0].sum() / -v[v <= 0].sum()), 2) if (v <= 0).any() and v[v <= 0].sum() < 0 else None
    by_date = [y[i] for i in order]
    day_no = np.array([rows[i]["entry"].toordinal() for i in order])
    return {"n": len(rows), "win_rate": round(float((y > 0).mean() * 100), 1), "avg_win_pct": round(float(win.mean()), 2) if len(win) else None,
            "avg_loss_pct": round(float(lose.mean()), 2) if len(lose) else None, "profit_factor": pf(y), "mean_net_pct": round(float(y.mean()), 3),
            "sum_net_pct": round(float(y.sum()), 1), "max_drawdown_pct": round(dd, 1), "t": tp.clustered_t(y, np.array([r["entry"].toordinal() for r in rows])),
            "pf_first_half": pf(np.array(by_date[:half])) if half else None, "pf_second_half": pf(np.array(by_date[half:])) if half else None,
            "mean_held": round(float(np.mean([r["held"] for r in rows])), 1)}


def control_rows(o, h, l, c, atr, days, plan: str, fee) -> list[dict]:
    """Every EVERY_NTH-th session entered with the plan: the market's own drift for the same stop and hold."""
    return trades_of(o, h, l, c, atr, days, list(range(55, len(c) - 1, EVERY_NTH)), plan, lambda d: fee(d)) if plan != "ride" else []


def run(data: Path | None, symbols: list[str] | None = None) -> dict:
    from backtest.core import engine
    from backtest.tools import ema_cross_timeframes_study as study
    from backtest.tools import owner_method_study as om
    from backtest.tools.tomorrow_watchlist_stretch_study import fee_pct
    from option_charges import load_costs
    study.lower_priority()
    ctx, cache, windows, root = om.load_context(data)
    dev, holdout_from = windows["development"], windows["holdout_from"]
    costs, regime = load_costs(), engine.regime_labeller(ctx)
    fees: dict = {}
    fee = lambda d: fees.setdefault(d, fee_pct(costs, d, NOTIONAL))
    cells = defaultdict(list)          # (group, setup, side, plan) -> rows
    ctrl = defaultdict(list)           # (group, side, plan) -> rows
    hold = defaultdict(list)           # group -> buy and hold %
    counted = defaultdict(int)
    for k, (symbol, _root, g) in enumerate(study.universe(cache, root)):
        if symbols and symbol not in symbols:
            continue
        bars = study.development_bars(cache.daily(symbol), dev, holdout_from)
        if len(bars) < MIN_BARS:
            continue
        group = "index" if g == 0 else "stock"
        counted[group] += 1
        days = [b.session for b in bars]
        base = {f: np.array([getattr(b, f) for b in bars], dtype=float) for f in ("open", "high", "low", "close")}
        hold[group].append((base["close"][-1] / base["open"][0] - 1) * 100)
        for side, m in (("long", 1.0), ("short", -1.0)):
            o, h, l, c = (m * base["open"], m * (base["low"] if m < 0 else base["high"]), m * (base["high"] if m < 0 else base["low"]), m * base["close"])
            atr = tp._floats(ind.atr(list(h), list(l), list(c), tp.ATR_PERIOD))
            for plan in PLANS:
                ctrl[(group, side, plan)].extend(control_rows(o, h, l, c, atr, days, plan, fee))
                for setup in SETUPS:
                    for r in trades_of(o, h, l, c, atr, days, signal_days(o, h, l, c, setup), plan, fee):
                        cells[(group, setup, side, plan)].append({**r, "regime": regime(r["entry"]) or "UNKNOWN", "symbol": symbol})
        if k % 25 == 0:
            print(f"{k + 1} {symbol}", file=sys.stderr, flush=True)
    out = {"label": LABEL, "range": windows["range"], "holdout_from": holdout_from, "instruments": dict(counted),
           "buy_and_hold_pct": {g: {"mean": round(float(np.mean(v)), 1), "median": round(float(np.median(v)), 1), "n": len(v)} for g, v in hold.items()},
           "setups": []}
    for (group, setup, side, plan), rows in sorted(cells.items()):
        s = stats(rows)
        control = stats(ctrl[(group, side, plan)])
        s.update({"group": group, "setup": setup, "side": side, "plan": plan, "control_mean_net_pct": control.get("mean_net_pct"),
                  "edge_over_control_pct": round(s["mean_net_pct"] - control["mean_net_pct"], 3) if control.get("n") else None})
        reg, per = defaultdict(list), defaultdict(list)
        for r in rows:
            reg[r["regime"]].append(r["net_pct"])
            per[r["symbol"]].append(r)
        one = [stats(v) for v in per.values()]      # each instrument on its own: the sum and drawdown that compare with its buy and hold
        s["per_instrument"] = {"mean_sum_net_pct": round(float(np.mean([x["sum_net_pct"] for x in one])), 1),
                               "mean_max_drawdown_pct": round(float(np.mean([x["max_drawdown_pct"] for x in one])), 1), "instruments": len(one)}
        s["by_regime"] = {k: {"n": len(v), "mean_net_pct": round(float(np.mean(v)), 3)} for k, v in sorted(reg.items())}
        out["setups"].append(s)
    return out


def text_of(out: dict) -> str:
    lines = [out["label"], f"range {out['range']}, holdout from {out['holdout_from']} untouched; instruments {out['instruments']}; buy and hold {out['buy_and_hold_pct']}", ""]
    f = lambda v: "-" if v is None else v
    lines.append("group  setup      side   plan    n   win%  avgW%  avgL%   PF   mean%  vs-market  DD%   t   PF 1st/2nd half")
    for s in out["setups"]:
        lines.append(f"{s['group']:6} {s['setup']:10} {s['side']:5} {s['plan']:7} {s['n']:5} {s['win_rate']:5} {f(s['avg_win_pct']):>6} {f(s['avg_loss_pct']):>6} "
                     f"{f(s['profit_factor']):>5} {s['mean_net_pct']:6} {f(s['edge_over_control_pct']):>8} {s['max_drawdown_pct']:6} {f(s['t'])} "
                     f"{f(s['pf_first_half'])}/{f(s['pf_second_half'])}  own sum {s['per_instrument']['mean_sum_net_pct']}% dd {s['per_instrument']['mean_max_drawdown_pct']}%")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--data", type=Path, default=None)
    ap.add_argument("--out", type=Path, default=None)
    ap.add_argument("--symbols", default=None)
    args = ap.parse_args(argv)
    out = run(args.data, args.symbols.split(",") if args.symbols else None)
    if args.out:
        args.out.write_text(json.dumps(out, indent=1, default=str), encoding="utf-8")
    print(text_of(out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
