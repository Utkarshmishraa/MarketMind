"""T-4333 exit study: the frozen entries and their paths, rebuilt from stored data. RESEARCH / SIMULATED only, read only.

A stored MODELLED option trade (``backtest/trades.jsonl``) names its entry (the symbol, the session, the fill bar, the fill premium, the
stop, the contract and its session IV). The path after it is the backtest's own: the underlying's stored 5-minute bars, priced through
``backtest.core.engine.premium_bars`` (Black-Scholes on the contract, the IV path of the model, the tick of the contract), exactly as the
engine priced the trade when it labelled it. This module only rebuilds that path as arrays; it never changes an entry. The rebuild is
checked against the stored label (``baseline_check``: the plan exit's net R from the path against the trade's own stored net R): a rebuild
that does not match its own source is not evidence.

The underlying arrays carry up to ``WARM_BARS`` bars of the earlier sessions before the session, so an indicator is not cold at the entry;
for a put trade (a short underlying) every underlying array is mirrored (``x = -price``), so each rule is written once for the long side.
"""
from __future__ import annotations

import math
from collections import defaultdict
from datetime import date, datetime
from pathlib import Path
from typing import Iterable, Iterator

import numpy as np

from backtest.research.exit_rules import Trade

WARM_BARS = 150
DEFAULT_TICK = 0.05


def underlying_name(symbol: str) -> str:
    from shared.contracts.kite_names import index_spot_name
    return index_spot_name(symbol)


def build_trade(row: dict, bars: list, daily_before: list, ctx) -> Trade | None:
    """One stored trade row + its underlying's 5-minute bars (all sessions, ascending) + the daily bars before the session -> a Trade, or None
    when the session's bars, the fill bar or the contract are missing (counted by the caller, never guessed)."""
    from backtest.core import engine
    from shared.contracts.option_contract import Contract
    session = date.fromisoformat(row["session"])
    own = [i for i, b in enumerate(bars) if b.session == session]
    if len(own) < 12 or not daily_before or not row.get("iv") or not row.get("strike") or not row.get("expiry"):
        return None
    first, last = own[0], own[-1]
    warm = bars[max(0, first - WARM_BARS):first]
    day = bars[first:last + 1]
    entry_at = datetime.fromisoformat(row["entry_at"])
    k = next((i for i, b in enumerate(day) if b.ts >= entry_at), None)
    if k is None:
        return None
    spec = (ctx.model.get("iv_model") or {})
    iv = engine.IvPath(float(row["iv"]), daily_before[-1].close, float(spec.get("spot_elasticity", 0.0)),
                       float(ctx.model.get("iv_floor", 0.1)), float(ctx.model.get("iv_cap", 1.2)))
    contract = Contract(str(row["contract"]), 0, str(row["symbol"]), date.fromisoformat(row["expiry"]), float(row["strike"]), str(row["side"]),
                        int(row["lot_size"]), tick_size=float(row.get("tick_size") or DEFAULT_TICK))
    prem = engine.premium_bars(day, contract, iv, ctx.rate, 5)
    allb = warm + day
    s0 = len(warm)
    n = len(allb)
    d = 1.0 if row["side"] == "CE" else -1.0
    nan = np.full(n, np.nan)
    po, ph, pl, pc = nan.copy(), nan.copy(), nan.copy(), nan.copy()
    po[s0:], ph[s0:] = [b.open for b in prem], [b.high for b in prem]
    pl[s0:], pc[s0:] = [b.low for b in prem], [b.close for b in prem]
    uo, uh = np.array([b.open for b in allb]), np.array([b.high for b in allb])
    ul, uc, uv = np.array([b.low for b in allb]), np.array([b.close for b in allb]), np.array([b.volume or 0 for b in allb], dtype=float)
    if d > 0:
        xo, xh, xl, xc = uo, uh, ul, uc
    else:
        xo, xh, xl, xc = -uo, -ul, -uh, -uc
    stored = (row["net_rupees"] / row["risk_rupees"]) if row.get("net_rupees") is not None and row.get("risk_rupees") else None
    return Trade(session=row["session"], side=str(row["side"]), lot=int(row["lot_size"]), entry=float(row["entry"]), stop=float(row["stop"]),
                 t1=(float(row["t1"]) if row.get("t1") is not None else None), entry_at=entry_at, ts=[None] * s0 + [b.ts for b in day],
                 po=po, ph=ph, pl=pl, pc=pc, xo=xo, xh=xh, xl=xl, xc=xc, xv=uv, s0=s0, i0=s0 + k, stored_net_r=stored,
                 meta={"symbol": row["symbol"], "family": row["family"], "iv": row["iv"], "contract": contract.tradingsymbol})


def by_symbol(rows: Iterable[dict]) -> Iterator[tuple[str, list[dict]]]:
    groups: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        groups[str(r["symbol"])].append(r)
    for symbol in sorted(groups):
        yield symbol, sorted(groups[symbol], key=lambda r: (r["session"], r["entry_at"]))


def capture(rows: Iterable[dict], cache, ctx, *, on_symbol=None) -> tuple[list[Trade], dict]:
    """Every row's Trade, read symbol by symbol (one symbol's bars in memory at a time). Returns (trades, {"rows", "built", "skipped": {reason: n}})."""
    trades: list[Trade] = []
    skipped: dict[str, int] = defaultdict(int)
    total = 0
    for symbol, group in by_symbol(rows):
        name = underlying_name(symbol)
        try:
            bars = cache.bars("5minute", name)
            daily = cache.daily(name)
        except Exception as exc:  # noqa: BLE001 - counted by reason, never silent
            skipped[f"bars unreadable ({type(exc).__name__})"] += len(group)
            total += len(group)
            continue
        for row in group:
            total += 1
            before = [b for b in daily if b.session < date.fromisoformat(row["session"])]
            t = build_trade(row, bars, before, ctx)
            if t is None:
                skipped["no session bars, fill bar, IV or contract"] += 1
            else:
                trades.append(t)
        if on_symbol:
            on_symbol(symbol, len(trades))
    return trades, {"rows": total, "built": len(trades), "skipped": dict(skipped)}


def baseline_check(trades: list[Trade], cost, tolerance: float = 0.05) -> dict:
    """The plan exit walked on the rebuilt path against the stored net R of the same trade (same bars, same cost model)."""
    from backtest.research import exit_rules as xr
    diffs = []
    for t in trades:
        mine = xr.net_r(t, xr.BASE, cost)
        if t.stored_net_r is not None and mine is not None and not math.isnan(mine):
            diffs.append(mine - t.stored_net_r)
    if not diffs:
        return {"n": 0}
    x = np.array(diffs)
    return {"n": len(x), "mean_difference_r": float(x.mean()), "mean_abs_difference_r": float(np.abs(x).mean()),
            "share_within_tolerance": float((np.abs(x) <= tolerance).mean()), "tolerance_r": tolerance}


# ── the My strategy rows: frozen signals of the live pass on the UNDERLYING (futures-like, one futures round trip) ──────

def futures_trades(inp, settings, strategy, cost_pct: float, symbol: str, family: str) -> list[Trade]:
    """The live My strategy ``strategy``'s signals over ``inp`` (``my_strategy_rules.live_signals``: the candle close that fired, the entry at
    that close, the ATR stop) as Trades on the underlying itself: the traded instrument is the underlying (mirrored for a short), the cost one
    futures round trip (``cost_pct`` of the entry, in price points: lot 1). A signal with no finished plan (an open one) is left out."""
    from datetime import timedelta
    from backtest.tools import my_strategy_rules as msr
    from ideas.ideas.lifecycle import plan_exit_time
    if strategy.holds_overnight:
        raise ValueError(f"{strategy.id}: the exit study covers same-day plans (this one holds overnight)")
    params = msr._route_params()
    exits = msr.exit_series(strategy.config["hold"]["horizon"], inp.intraday, msr._route_params(), inp.bar_minutes)
    days = sorted(inp.intraday)
    out: list[Trade] = []
    for day, at, signal, ev in msr.live_signals(inp, settings, strategy, exits):
        if ev.get("gross_pct") is None or ev.get("stop") is None:
            continue
        d = float(ev["side"])
        i = days.index(day)
        warm = [b for dd in days[max(0, i - 3):i] for b in inp.intraday[dd]][-WARM_BARS:]
        cut = datetime.combine(day, plan_exit_time(params, day), at.tzinfo)   # the plan's own exit: the path ends there, as the stored label
        today = [b for b in inp.intraday[day] if b.ts + timedelta(minutes=inp.bar_minutes) <= cut]
        k = next((j for j, b in enumerate(today) if b.ts >= at), None)
        if k is None or k >= len(today) - 1:
            continue
        allb = warm + today
        s0 = len(warm)
        o, h = np.array([b.open for b in allb]), np.array([b.high for b in allb])
        lo, c = np.array([b.low for b in allb]), np.array([b.close for b in allb])
        v = np.array([b.volume or 0 for b in allb], dtype=float)
        xo, xh, xl, xc = (o, h, lo, c) if d > 0 else (-o, -lo, -h, -c)
        entry, stop = d * float(ev["entry_price"]), d * float(ev["stop"])
        if not entry > stop:
            continue
        pts = cost_pct / 100.0 * abs(float(ev["entry_price"]))
        stored = (float(ev["gross_pct"]) / 100.0 * abs(float(ev["entry_price"])) - pts) / (entry - stop)
        tgt = ev.get("target")
        out.append(Trade(session=day.isoformat(), side="LONG" if d > 0 else "SHORT", lot=1, entry=entry, stop=stop,
                         t1=(d * float(tgt) if tgt is not None else None), entry_at=at, ts=[None] * s0 + [b.ts for b in today],
                         po=xo.copy(), ph=xh.copy(), pl=xl.copy(), pc=xc.copy(), xo=xo, xh=xh, xl=xl, xc=xc, xv=v, s0=s0, i0=s0 + k,
                         stored_net_r=stored, meta={"symbol": symbol, "family": family, "cost_points": pts}))
    return out


def futures_cost(t: Trade, price: float, j: int, why: str) -> float:
    """One futures round trip in price points (lot 1), the library's own fee schedule on the signal day (set on the trade at capture)."""
    return float(t.meta["cost_points"])
