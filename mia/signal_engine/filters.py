"""Optional candidate filters from the user's draft (T-303): VWAP side, PDH/PDL proximity, relative-volume minimum.

Every filter is OFF by default (``candidate_filters.*.enabled: false`` in signal_engine.yaml), so the engine's behaviour is
unchanged until someone switches one on. When on, a filter is ONE MORE fail-closed condition of the CE/PE rules: an unknown
input gives ``Condition.ok = None`` which counts as NOT satisfied. UNPROVEN / UNCALIBRATED / observe-only: nothing here is
tuned; the replay harness (``replay_report --filter-compare``) compares each filter off/on on identical data.

Pure functions: no I/O, no clock, no config object needed beyond the ``candidate_filters`` mapping.
"""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any, Optional, Sequence

from .bars import to_ist
from .scanner import RvolProfile, SESSION_MINUTES, minute_offset, vwap_from_bars
from .types import Bar, Condition

FILTER_IDS = ("filter_vwap", "filter_pdh_pdl", "filter_rvol")


def any_enabled(fcfg) -> bool:
    return bool(fcfg.vwap_side.enabled or fcfg.pdh_pdl.enabled or fcfg.rvol.enabled)


def _closed_before(bars_1m: Sequence[Bar], close: datetime) -> list[Bar]:
    """Today's 1m bars that were CLOSED at ``close`` (bar open + 1 minute <= close): no look-ahead."""
    uniq = {to_ist(b.ts_open): b for b in bars_1m if to_ist(b.ts_open) + timedelta(minutes=1) <= close}   # one bar per minute
    return [uniq[k] for k in sorted(uniq)]


def rvol_at(profile: Optional[RvolProfile], closed_1m: Sequence[Bar], close: datetime) -> Optional[float]:
    """Time-of-day relative volume at ``close``: cumulative volume so far / average cumulative volume of the same minute offset."""
    if profile is None or not closed_1m:
        return None
    since_open = minute_offset(close)                    # minutes from the schedule's open of that day (None: no era)
    if since_open is None:
        return None
    offset = since_open - 1                              # last closed minute
    if not (0 <= offset < SESSION_MINUTES):
        return None
    base = profile.avg[offset]
    if base is None or base <= 0:
        return None
    return sum(int(b.v or 0) for b in closed_1m) / base


def build_inputs(fcfg, *, today_1m: Sequence[Bar], close: datetime, profile: Optional[RvolProfile],
                 pdh: Optional[float], pdl: Optional[float]) -> Optional[dict]:
    """The filter inputs of ONE closed 5m bar (None when every filter is off, so the context is unchanged)."""
    if fcfg is None or not any_enabled(fcfg):
        return None
    closed = _closed_before(today_1m, to_ist(close))
    out: dict[str, Any] = {}
    if fcfg.vwap_side.enabled:
        out["vwap_side"] = {"vwap": vwap_from_bars(closed)}
    if fcfg.pdh_pdl.enabled:
        out["pdh_pdl"] = {"pdh": pdh, "pdl": pdl, "proximity_atr": float(fcfg.pdh_pdl.proximity_atr)}
    if fcfg.rvol.enabled:
        out["rvol"] = {"rvol": rvol_at(profile, closed, to_ist(close)), "min_ratio": float(fcfg.rvol.min_ratio)}
    return out


def _f(x: Optional[float]) -> str:
    return "n/a" if x is None else f"{x:,.2f}"


def conditions(inputs: Optional[dict], s: int, close: float, atr: Optional[float]) -> list[Condition]:
    """Extra conditions for side ``s`` (+1 CE, -1 PE) on a bar closing at ``close``. Empty when no filter is enabled."""
    if not inputs:
        return []
    out: list[Condition] = []
    v = inputs.get("vwap_side")
    if v is not None:
        vw = v.get("vwap")
        if vw is None:
            out.append(Condition("filter_vwap", "VWAP unavailable (no volume yet)", None, close, None))
        else:
            out.append(Condition("filter_vwap", f"5m close {_f(close)} {'>' if s > 0 else '<'} VWAP {_f(vw)}",
                                 s * (close - vw) > 0, close, vw))
    p = inputs.get("pdh_pdl")
    if p is not None:
        level = p.get("pdh") if s > 0 else p.get("pdl")
        name = "PDH" if s > 0 else "PDL"
        prox = float(p["proximity_atr"])
        if level is None or atr is None or atr <= 0:
            out.append(Condition("filter_pdh_pdl", f"{name} or ATR unavailable", None, close, level))
        else:
            gap = s * (level - close)               # distance still to travel to the level (>0: level not yet passed)
            blocked = 0 <= gap < prox * atr
            out.append(Condition("filter_pdh_pdl",
                                 f"{gap / atr:.2f} ATR {'below' if s > 0 else 'above'} {name} {_f(level)} (blocked inside {prox:g} ATR)"
                                 if gap >= 0 else f"already beyond {name} {_f(level)} by {-gap / atr:.2f} ATR",
                                 not blocked, gap / atr, prox))
    r = inputs.get("rvol")
    if r is not None:
        rv, mn = r.get("rvol"), float(r["min_ratio"])
        if rv is None:
            out.append(Condition("filter_rvol", "relative volume unavailable (no profile / index)", None, None, mn))
        else:
            out.append(Condition("filter_rvol", f"relative volume {rv:.2f}x (min {mn:g}x)", rv >= mn, rv, mn))
    return out
