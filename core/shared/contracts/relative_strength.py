"""T-3767: the intraday relative-strength map (the pure maths, the dispersion line, the turns and the leader record). It lives in
shared.contracts because the ideas service reads it (the Next up scan's per-close map) and the research tests drive it; neither imports
the other's package (T-3377). RESEARCH / UNCALIBRATED, decision support only.

Relative strength here is a plain difference of window returns, in percentage points: a stock against its sector (the equal-weight
mean return of the sector's members that have a return, at least ``MIN_SECTOR_NAMES`` of them), a stock against the index, and a
sector against the index. The same function serves the 15-minute window and the session so far; the caller passes each window's
returns. It is NOT the signal-side-adjusted RS of the research features (backtest.selection.features), which signs by trade direction.

* ``dispersion``: "rotation" when at least ``ROTATION_SHARE`` of the sectors are moving the other way from the index (a sector
  return of the opposite sign beyond ``FLAT_BAND`` pp), otherwise "all together"; the counts are in the line.
* ``turns``: names whose RS against their sector changed sign between two maps by more than ``TURN_BAND`` pp on each side
  (feeds the awareness feed for positions and watch names).
* ``grade_leaders``: "the RS leader at the call beat its sector to the close, x of n", counted from stored leaders.
Every threshold is an UNCALIBRATED convention.
"""
from __future__ import annotations

LABEL = ("RESEARCH / UNCALIBRATED: returns over the same window compared by difference; a leader today is not a forecast "
         "for tomorrow")
MIN_SECTOR_NAMES = 3
ROTATION_SHARE = 1.0 / 3.0   # UNCALIBRATED: a third of the sectors against the index is rotation
FLAT_BAND = 0.10             # pp: a return inside this band is flat, not a direction
TURN_BAND = 0.10             # pp: an RS change counts as a turn only from beyond this on each side


def window_return(bars: list, start, end) -> float | None:
    """The percent move over a window from 1-minute (or any) bars: the open of the first bar at or after ``start`` to the close
    of the last bar opening before ``end``. None when the window holds no bar or the first open is not positive."""
    inside = sorted((b for b in bars if start <= b.ts < end), key=lambda b: b.ts)
    if not inside or not inside[0].open or inside[0].open <= 0:
        return None
    return (inside[-1].close - inside[0].open) / inside[0].open * 100.0


def _sign(x: float, band: float) -> int:
    return 1 if x > band else -1 if x < -band else 0


def rs_map(returns: dict[str, float | None], sector_of: dict[str, str], index_pct: float | None) -> dict:
    """{"stocks": {symbol: {"ret", "rs_vs_sector", "rs_vs_index"}}, "sectors": {sector: {"ret", "n", "rs_vs_index"}},
    "dispersion": {...}}. A name with no return or no sector is left out of the sector maths; a sector with too few names
    has "ret" None and says why."""
    members: dict[str, list[str]] = {}
    for symbol, ret in returns.items():
        if ret is not None and sector_of.get(symbol):
            members.setdefault(sector_of[symbol], []).append(symbol)
    sectors = {}
    for sector, names in sorted(members.items()):
        if len(names) < MIN_SECTOR_NAMES:
            sectors[sector] = {"ret": None, "n": len(names), "rs_vs_index": None,
                               "words": f"too few names ({len(names)} of {MIN_SECTOR_NAMES})"}
            continue
        ret = sum(returns[s] for s in names) / len(names)
        sectors[sector] = {"ret": round(ret, 4), "n": len(names),
                           "rs_vs_index": None if index_pct is None else round(ret - index_pct, 4)}
    stocks = {}
    for symbol, ret in sorted(returns.items()):
        if ret is None:
            continue
        sector = sectors.get(sector_of.get(symbol) or "", {})
        stocks[symbol] = {"ret": round(ret, 4), "sector": sector_of.get(symbol),
                          "rs_vs_sector": None if sector.get("ret") is None else round(ret - sector["ret"], 4),
                          "rs_vs_index": None if index_pct is None else round(ret - index_pct, 4)}
    return {"label": LABEL, "index_pct": index_pct, "stocks": stocks, "sectors": sectors,
            "dispersion": dispersion(sectors, index_pct)}


def dispersion(sectors: dict, index_pct: float | None) -> dict:
    """'rotation' or 'all together' and the counts behind it; 'not read' when the index or every sector return is missing."""
    rets = [s["ret"] for s in sectors.values() if s.get("ret") is not None]
    if index_pct is None or not rets:
        return {"state": "not read", "words": "not enough sector data to read the day"}
    direction = _sign(index_pct, FLAT_BAND)
    against = sum(1 for r in rets if direction != 0 and _sign(r, FLAT_BAND) == -direction)
    if direction == 0:   # a flat index: rotation is sectors pulling apart
        against = min(sum(1 for r in rets if _sign(r, FLAT_BAND) > 0), sum(1 for r in rets if _sign(r, FLAT_BAND) < 0))
    state = "rotation" if against / len(rets) >= ROTATION_SHARE else "all together"
    return {"state": state, "against_index": against, "sectors": len(rets),
            "words": f"{state}: {against} of {len(rets)} sectors moving against the index"}


def turns(before: dict, after: dict) -> list[dict]:
    """The names whose RS against their sector turned (changed sign, each side beyond ``TURN_BAND``) from ``before`` to ``after``."""
    out = []
    for symbol, row in sorted((after.get("stocks") or {}).items()):
        a, b = row.get("rs_vs_sector"), ((before.get("stocks") or {}).get(symbol) or {}).get("rs_vs_sector")
        if a is None or b is None:
            continue
        if (b > TURN_BAND and a < -TURN_BAND) or (b < -TURN_BAND and a > TURN_BAND):
            out.append({"symbol": symbol, "from": b, "to": a, "turn": "up" if a > 0 else "down"})
    return out


def leader(stocks: dict, sector: str | None = None) -> str | None:
    """The name with the highest RS against its sector (inside ``sector`` when given); ties by name."""
    rows = [(v["rs_vs_sector"], s) for s, v in stocks.items()
            if v.get("rs_vs_sector") is not None and (sector is None or v.get("sector") == sector)]
    return min(rows, key=lambda r: (-r[0], r[1]))[1] if rows else None


def grade_leaders(records: list[dict]) -> dict:
    """``records``: {"symbol", "rs_at_call", "rs_at_close"} of each day's leader. 'Beat its sector to the close' = RS at the
    close above 0. Days with no close RS are counted apart, never as misses."""
    read = [r for r in records if r.get("rs_at_close") is not None]
    beat = sum(1 for r in read if r["rs_at_close"] > 0)
    line = f"the RS leader at the call beat its sector to the close {beat} of {len(read)} times" if read else "no record yet"
    return {"label": LABEL, "days": len(records), "read": len(read), "beat": beat, "unread": len(records) - len(read), "line": line}
