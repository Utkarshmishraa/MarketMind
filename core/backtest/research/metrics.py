"""The one drawdown definition, the day-clustered bootstrap and P&L concentration (MM-MVP-020 / 025). SIMULATED.

**Maximum drawdown (the only definition, owner MVP 11 Nov 2026).** The largest fall, in rupees, of the cumulative
REALISED net P&L from its running peak, with each trade's result booked at its exit minute and every trade closing in
the same minute booked together (one step). The curve starts at 0 and runs chronologically over every session.

Why (reconciliation of the 10 Nov reports): the matrix table showed ₹50,073 for the regime router out-of-sample and the
portfolio table ₹52,788 for the same 571 trades and the same ₹290,741. Both summed the trades in ALERT order, and 113
groups of alerts (up to 31) fired in the same second: the matrix kept the replay's file order inside a group, the
portfolio sorted it by symbol. The figure depended on an arbitrary tie order. Booking at the exit (when a result is
known) and summing a minute's exits together is independent of any tie order, and is what a trader's account shows.
"""
from __future__ import annotations

from collections import defaultdict

DEFINITION = ("maximum drawdown = the largest fall of cumulative realised net P&L from its running peak, each trade "
              "booked at its exit minute, trades closing in the same minute booked together (independent of tie order)")


def _minute(stamp: str) -> str:
    return str(stamp)[:16]


def max_drawdown(trades: list[dict], net_key: str = "net", exit_key: str = "exit_at") -> float:
    """The module's one definition. ``trades``: dicts with a net (None = not booked) and an ISO exit time."""
    steps: dict[str, float] = defaultdict(float)
    for t in trades:
        if t.get(net_key) is None or not t.get(exit_key):
            continue
        steps[_minute(t[exit_key])] += float(t[net_key])
    peak = cum = dd = 0.0
    for key in sorted(steps):
        cum += steps[key]
        peak = max(peak, cum)
        dd = max(dd, peak - cum)
    return round(dd, 2)


def day_totals(trades: list[dict], days: list[str], net_key: str = "net", day_key: str = "session") -> dict:
    out = {d: 0.0 for d in days}
    for t in trades:
        if t.get(net_key) is not None and t.get(day_key) in out:
            out[t[day_key]] += float(t[net_key])
    return out


def bootstrap(trades: list[dict], days: list[str], n: int = 5000, seed: int = 20261111, level: float = 0.95,
              net_key: str = "net") -> dict:
    """Day-clustered bootstrap: resample whole sessions with replacement (a day with no trade counts 0), ``n`` times
    with a fixed seed. Returns the observed total and per-day mean with the percentile interval of each, and the share
    of resamples whose total is above 0."""
    per_day = day_totals(trades, days, net_key)
    values = [per_day[d] for d in days]
    if not values:
        return {"days": 0, "total": 0.0, "total_lo": None, "total_hi": None, "day_mean": None, "day_lo": None,
                "day_hi": None, "p_positive": None, "n": n, "seed": seed}
    from backtest.quant.resample import cluster_means
    k = len(values)
    means, _ = cluster_means(values, reps=int(n), seed=seed)
    totals = sorted(float(m) * k for m in means)
    lo_i, hi_i = int((1 - level) / 2 * n), int((1 + level) / 2 * n) - 1
    total = sum(values)
    return {"days": k, "total": round(total, 2), "total_lo": round(totals[lo_i], 2), "total_hi": round(totals[hi_i], 2),
            "day_mean": round(total / k, 2), "day_lo": round(totals[lo_i] / k, 2), "day_hi": round(totals[hi_i] / k, 2),
            "p_positive": round(sum(1 for t in totals if t > 0) / n, 4), "n": n, "seed": seed}


def concentration(trades: list[dict], key, top: int = 5, net_key: str = "net") -> dict:
    """The share of the total net from the ``top`` best groups (``key``: a field name or a function of a trade).
    ``share`` is None when the total is not positive (a share of a loss says nothing)."""
    fn = key if callable(key) else (lambda t: t.get(key))
    groups: dict = defaultdict(float)
    for t in trades:
        if t.get(net_key) is not None:
            groups[fn(t)] += float(t[net_key])
    ranked = sorted(groups.items(), key=lambda kv: -kv[1])
    best = ranked[:top]
    total = sum(groups.values())
    best_sum = sum(v for _, v in best)
    return {"groups": len(groups), "total": round(total, 2), "top": [(g, round(v, 2)) for g, v in best],
            "top_sum": round(best_sum, 2), "share": round(best_sum / total, 4) if total > 0 else None,
            "without_top": round(total - best_sum, 2)}


def summary(trades: list[dict], days: list[str], net_key: str = "net") -> dict:
    """Trades, total, per trade, win rate (net > 0), profit factor, the one maximum drawdown, positive days."""
    nets = [float(t[net_key]) for t in trades if t.get(net_key) is not None]
    gain, loss = sum(n for n in nets if n > 0), -sum(n for n in nets if n < 0)
    per_day = day_totals(trades, days, net_key)
    return {"trades": len(nets), "total": round(sum(nets), 2),
            "per_trade": round(sum(nets) / len(nets), 2) if nets else None,
            "win": round(sum(1 for n in nets if n > 0) / len(nets), 4) if nets else None,
            "pf": round(gain / loss, 2) if loss else (None if not gain else float("inf")),
            "max_dd": max_drawdown(trades, net_key), "pos_days": sum(1 for v in per_day.values() if v > 0),
            "days": len(days)}
