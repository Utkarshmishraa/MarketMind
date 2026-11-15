"""T-3454: a research row charged as a futures round trip (``costs: futures``) is scored on the symbol's CASH / INDEX bars, not on the
future's own prices (the library holds no intraday futures history). Its result says so (``CASH_BARS_FUTURES_PROXY``) and carries the
measured gap the proxy leaves out: the basis drift of the front-month future against the cash close, per session held, from NSE's real
F&O end-of-day closes (the T-3449 store, ``backtest.tools.fo_bhavcopy``), development dates only (never the holdout).

drift(d0 -> d1) = basis(d0) - basis(d1), basis = (future close / cash close - 1) x 100, the same contract on both days (the front month
alive on d1; a roll day is never a pair). A long future earns the cash move less this drift, a short one the cash move plus it. Measured,
not charged: the row's figure stays the cash proxy, labelled, with this number beside it.
"""
from __future__ import annotations

from datetime import date
from statistics import mean

FUTURES_PROXY = "CASH_BARS_FUTURES_PROXY"
LABEL = ("cash bars as a futures proxy: gross is the cash / index move, charged one futures round trip; the basis drift a future adds "
         "over the hold is measured from NSE F&O end-of-day closes (per session: a long pays it, a short earns it) and not charged")


def drifts(cash: dict[date, float], futures: dict[date, dict[str, float]]) -> list[float]:
    """Every consecutive (d0, d1) pair of trade dates in both series with the same front contract (nearest expiry on or after d1), in %."""
    days = sorted(d for d in futures if d in cash and cash[d])
    out = []
    for d0, d1 in zip(days, days[1:]):
        live = sorted(e for e in futures[d0] if e >= d1.isoformat() and e in futures[d1])
        if not live:
            continue
        e = live[0]
        b0 = (futures[d0][e] / cash[d0] - 1) * 100
        b1 = (futures[d1][e] / cash[d1] - 1) * 100
        out.append(b0 - b1)
    return out


def measured(data, symbols: list[str], name_of) -> dict:
    """The proxy block of a futures row: its label and the mean drift per session over ``symbols`` (memoised per symbol on ``data``)."""
    memo = data.__dict__.setdefault("_basis_drift", {})
    try:
        store = data._fo_store()
    except FileNotFoundError as exc:
        return {"basis": FUTURES_PROXY, "label": LABEL, "measured": None, "why": str(exc)}
    values: list[float] = []
    covered = 0
    for s in symbols:
        if s not in memo:
            cash = {b.session: float(b.close) for b in data.daily(s) if b.session.isoformat() in data.development}
            memo[s] = drifts(cash, store.futures(name_of(s), data.holdout_from))
        values += memo[s]
        covered += bool(memo[s])
    if not values:
        return {"basis": FUTURES_PROXY, "label": LABEL, "measured": None, "why": "no futures close on a development date of these symbols"}
    return {"basis": FUTURES_PROXY, "label": LABEL,
            "measured": {"drift_pct_per_session": round(mean(values), 5), "pairs": len(values), "symbols": covered,
                         "source": "NSE F&O bhavcopy end-of-day closes (fo_eod store), development dates only"}}
