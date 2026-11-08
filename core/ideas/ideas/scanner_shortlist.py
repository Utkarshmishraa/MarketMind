"""T-2686: the scanner score of one stock from its batch quote and previous-day context (gap, volume pace, previous-day
high / low break, strength against NIFTY 50, VWAP side). The evening watchlist build (ideas/tomorrow_watchlist.py) ranks
the F&O stocks with it. Pure, no I/O; every threshold is UNCALIBRATED. Unknown inputs give no reason (never a guessed
number).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping

COMPONENT_CAP = 3.0      # one filter alone can add at most this much to a score (a 9 % gap is not 9 reasons)
BREAK_SCORE = 2.0        # live price beyond the previous-day level
CONFIRMED_BREAK_SCORE = 2.5   # the collector's closed 5-minute bar beyond it
VWAP_SCORE = 0.5         # a supporting reason only
NEAR_SCORE = 1.0         # near the previous-day level (the old hot rule)
CONFIRMED_UP, CONFIRMED_DOWN = "BREAKOUT_PDH", "BREAKDOWN_PDL"


@dataclass(frozen=True)
class ShortlistSettings:
    """The score's thresholds. UNCALIBRATED."""
    top_n: int = 20
    gap_pct: float = 1.0
    volume_x: float = 1.5
    rs_pct: float = 1.0


def _num(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def _pct(value: float | None, base: float | None) -> float | None:
    if value is None or base is None or base <= 0:
        return None
    return (value - base) / base * 100.0


def volume_pace(volume: float | None, avg_daily: float | None, elapsed: float | None) -> float | None:
    """Today's volume against the average day's volume scaled to the share of the session gone (0 < elapsed <= 1)."""
    if volume is None or avg_daily is None or avg_daily <= 0 or elapsed is None or elapsed <= 0:
        return None
    return volume / (avg_daily * min(1.0, elapsed))


def score_symbol(quote: Mapping, prev, *, nifty_change: float | None, collector: Mapping | None,
                 near: float | None, hot_atr: float, vwap: float | None, elapsed: float | None,
                 cfg: ShortlistSettings) -> tuple[float, list[str]]:
    """(score, reasons in plain words) of one stock. ``quote``: a batch quote row (last_price, open, close = previous
    close, volume, average_price); ``prev``: the previous session's daily context (high, low, close, avg_volume20)."""
    price = _num(quote.get("last_price"))
    pdc = _num(quote.get("close")) or _num(getattr(prev, "close", None))
    change = _pct(price, pdc)
    up = change is None or change >= 0
    score, reasons = 0.0, []

    gap = _pct(_num(quote.get("open")), pdc)
    if gap is not None and abs(gap) >= cfg.gap_pct:
        score += min(COMPONENT_CAP, abs(gap) / cfg.gap_pct)
        reasons.append(f"opened {abs(gap):.1f}% {'higher' if gap > 0 else 'lower'}")

    tags = set((collector or {}).get("tags") or ())
    rel = _num((collector or {}).get("rel_volume"))
    if rel is None:
        rel = volume_pace(_num(quote.get("volume")), _num(getattr(prev, "avg_volume20", None)), elapsed)
    if rel is not None and rel >= cfg.volume_x:
        score += min(COMPONENT_CAP, rel / cfg.volume_x)
        reasons.append(f"volume {rel:.1f}x its usual")

    pdh, pdl = _num(getattr(prev, "high", None)), _num(getattr(prev, "low", None))
    broke = False
    if CONFIRMED_UP in tags or CONFIRMED_DOWN in tags:
        upward = CONFIRMED_UP in tags and (CONFIRMED_DOWN not in tags or up)
        score += CONFIRMED_BREAK_SCORE
        reasons.append("closed above yesterday's high" if upward else "closed below yesterday's low")
        broke = True
    elif price is not None and pdh is not None and price > pdh:
        score += BREAK_SCORE
        reasons.append("above yesterday's high")
        broke = True
    elif price is not None and pdl is not None and price < pdl:
        score += BREAK_SCORE
        reasons.append("below yesterday's low")
        broke = True
    if not broke and near is not None and near <= hot_atr and price is not None and pdh is not None and pdl is not None:
        score += NEAR_SCORE
        reasons.append("near yesterday's high" if abs(pdh - price) <= abs(price - pdl) else "near yesterday's low")

    if change is not None and nifty_change is not None:
        rs = change - nifty_change
        if abs(rs) >= cfg.rs_pct:
            score += min(COMPONENT_CAP, abs(rs) / cfg.rs_pct)
            reasons.append(f"{abs(rs):.1f}% {'stronger' if rs > 0 else 'weaker'} than NIFTY")

    if price is not None and vwap is not None and change is not None and change != 0:
        if (price > vwap) == (change > 0) and price != vwap:
            score += VWAP_SCORE
            reasons.append("above the day's average price (VWAP)" if price > vwap
                           else "below the day's average price (VWAP)")
    return round(score, 2), reasons


