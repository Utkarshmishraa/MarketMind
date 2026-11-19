"""T-3766: unusual single-strike activity on the option chain, and its record (slice: the pure detector and the grader; the
chain page mark and the feed come after). RESEARCH / UNCALIBRATED, decision support only, never a gate.

A strike's open-interest change or volume is UNUSUAL when it is above the 95th percentile of the SAME side at the SAME distance
from the at-the-money strike (in strikes) at the same time of day over the last 20 sessions (``norm``). A norm with fewer than
``MIN_NORM`` values judges nothing. Each event names its side (CE / PE) and its build-up class from the price and OI change
(``buildup``: the usual four-way reading, a CONVENTION not verified from an exchange document: UNVALIDATED).

Intraday open interest exists only from 15 Oct 2026, so the record says "not measured yet" until an index has ``MIN_EVENTS``
graded events (``grade_events``). Its measure: by the close, did the underlying end nearer to the strike than where it was
when the event fired, against the share of all strike-slots for which that happens (the base).
"""
from __future__ import annotations

from backtest.baseline import wilson_interval
from backtest.research.time_profile import quantile

LABEL = ("RESEARCH / UNCALIBRATED: a strike far above its own normal for the time of day; the build-up class is a convention, "
         "and what it means for price is measured below, not assumed")
LEVEL = 95
MIN_NORM = 20           # the ticket's 20 sessions
MIN_EVENTS = 40         # the ticket's n >= 40 events per index before the record reads as measured
METRICS = ("oi_change", "volume")
BUILDUP = {(True, True): "LONG_BUILDUP", (False, True): "SHORT_BUILDUP", (True, False): "SHORT_COVERING",
           (False, False): "LONG_UNWINDING"}


def buildup(price_change: float | None, oi_change: float | None) -> str | None:
    """Price up / OI up = long build-up, price down / OI up = short build-up, price up / OI down = short covering, price down /
    OI down = long unwinding. None when either change is missing or zero."""
    if not price_change or not oi_change:
        return None
    return BUILDUP[(price_change > 0, oi_change > 0)]


def detect(current: dict, norms: dict) -> list[dict]:
    """``current``: {(side, steps_from_atm): {"strike", "oi_change", "volume", "price_change"}} for this time slot. ``norms``:
    {(side, steps_from_atm): {"oi_change": [past values], "volume": [past values]}} over the last 20 sessions at this time.
    -> one event per strike and metric above the 95th percentile of its norm, in a stable order."""
    out = []
    for key in sorted(current, key=str):
        row, past = current[key], norms.get(key) or {}
        for metric in METRICS:
            value, values = row.get(metric), [v for v in (past.get(metric) or []) if v is not None]
            if value is None or len(values) < MIN_NORM:
                continue
            edge = quantile(values, LEVEL)
            if value > edge:
                out.append({"side": key[0], "steps_from_atm": key[1], "strike": row.get("strike"), "metric": metric,
                            "value": value, "edge": round(edge, 4), "above": f"p{LEVEL}", "sessions": len(values),
                            "buildup": buildup(row.get("price_change"), row.get("oi_change"))})
    return out


def toward(event_price: float, close: float, strike: float) -> bool:
    """The underlying ended the session nearer to the strike than where it was when the event fired."""
    return abs(close - strike) < abs(event_price - strike)


def grade_events(events: list[dict], base_toward: float | None) -> dict:
    """``events``: dicts with ``index``, ``strike``, ``price`` (underlying when it fired) and ``close`` (its close that day).
    Per index: n, how many moved toward the strike, the share with its interval and the base share. Below ``MIN_EVENTS`` the
    index says 'not measured yet' and shows no share."""
    by: dict[str, list[dict]] = {}
    for e in events:
        by.setdefault(e["index"], []).append(e)
    out = {}
    for index, rows in sorted(by.items()):
        n = len(rows)
        entry: dict = {"events": n, "measured": n >= MIN_EVENTS}
        if n < MIN_EVENTS:
            entry["words"] = f"not measured yet ({n} of {MIN_EVENTS} events)"
        else:
            k = sum(1 for r in rows if toward(r["price"], r["close"], r["strike"]))
            entry.update({"toward": k, "toward_pct": round(k / n * 100, 1), "interval": wilson_interval(k, n),
                          "base_pct": None if base_toward is None else round(base_toward * 100, 1)})
        out[index] = entry
    return {"label": LABEL, "min_events": MIN_EVENTS, "indices": out}
