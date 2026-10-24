"""Validators for candles and quotes. See the package docstring for the state model."""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import datetime, time, timedelta
from typing import Iterable, Optional, Sequence

QUALITY_STATES = ("VALID", "DELAYED", "INCOMPLETE", "SUSPECT", "UNAVAILABLE")
SEGMENT_FOR_KIND = {"STOCK": "CM_CAS", "INDEX": "INDEX"}     # F&O stocks and NSE indices (config/session_schedule.yaml)


def _continuous_window(day, kind: str = "STOCK") -> Optional[tuple[time, time]]:
    """[open, close) of the continuous session for ``day`` from the single effective-dated schedule (D-003; G8 #6:
    the day's own era, so Muhurat's 14:20 open is not ~305 "missing" bars from 09:15). Recorded history is judged by
    the times of the date's era (``any_day``: the bars prove the session even in a year whose holiday list is not
    verified); None when no era covers the date (callers must then say UNVERIFIED, never guess 09:15 / 15:30)."""
    import market_schedule
    try:
        return market_schedule.load().window(day, SEGMENT_FOR_KIND.get(kind, "CM_CAS"), any_day=True)
    except Exception:
        return None


def session_close(day, kind: str = "STOCK") -> Optional[time]:
    window = _continuous_window(day, kind)
    return window[1] if window else None


def _minute(t: time) -> int:
    return t.hour * 60 + t.minute


@dataclass(frozen=True)
class BarQuality:
    state: str
    reasons: tuple[str, ...] = field(default_factory=tuple)


def _finite_positive(*values) -> bool:
    return all(isinstance(v, (int, float)) and math.isfinite(v) and v > 0 for v in values)


def candle_quality(ts: datetime, o, h, l, c, v, *, interval_minutes: int = 1, kind: str = "STOCK",
                   prev_close: Optional[float] = None, max_jump_pct: float = 20.0,
                   close: Optional[time] = None) -> BarQuality:
    """One candle. SUSPECT: impossible OHLC, non-positive prices, negative volume, outside the session, misaligned
    timestamp, or a jump beyond ``max_jump_pct`` from the previous bar's close within the same day.

    T-1545: ``max_jump_pct`` (20 %) is an UNCALIBRATED data-quality heuristic (settings registry
    data.candle_max_jump_pct), NOT an exchange limit. NSE price bands do not cap moves at 20 %: futures have a dynamic
    +/-10 % band that flexes in +5, +5, +3, +3, then +2 % steps, and options have delta-based operating ranges that
    flex at 90 % of the range (NSE/FAOP/73928 consolidated circular sec. 1.6(A)-(C),
    https://nsearchives.nseindia.com/content/circulars/FAOP73928.zip, retrieved 2026-10-23). It is applied only to
    STOCK and INDEX bars (split_valid callers), never to option premiums."""
    reasons: list[str] = []
    if not _finite_positive(o, h, l, c):
        return BarQuality("SUSPECT", ("non-positive or non-finite price",))
    if not (l <= min(o, c) and h >= max(o, c) and l <= h):
        reasons.append(f"OHLC inconsistent (o={o}, h={h}, l={l}, c={c})")
    if v is None or (isinstance(v, (int, float)) and (not math.isfinite(v) or v < 0)):
        reasons.append("volume missing or negative")
    elif kind == "STOCK" and v == 0 and interval_minutes >= 1440:
        reasons.append("zero daily volume on a stock")
    if interval_minutes < 1440:
        t = ts.time()
        window = _continuous_window(ts.date(), kind)
        end = close if close is not None else (window[1] if window else None)
        if window is None or end is None:
            reasons.append("no verified session schedule for this day")
        else:
            if t < window[0] or t >= end:
                reasons.append(f"outside the session ({t.strftime('%H:%M')})")
            if (_minute(t) - _minute(window[0])) % interval_minutes or ts.second:
                reasons.append("timestamp not aligned to the interval")
    if prev_close and _finite_positive(prev_close) and abs(c / prev_close - 1) * 100 > max_jump_pct:
        reasons.append(f"close moved {abs(c / prev_close - 1) * 100:.1f}% from the previous close")
    return BarQuality("SUSPECT" if reasons else "VALID", tuple(reasons))


def quote_quality(exchange_ts: Optional[datetime], now: datetime, last_price, *, stale_after_s: float = 10.0,
                  unavailable_after_s: float = 300.0) -> BarQuality:
    """A live quote: UNAVAILABLE without a price or timestamp, DELAYED past ``stale_after_s``."""
    if exchange_ts is None or not _finite_positive(last_price if last_price is not None else -1):
        return BarQuality("UNAVAILABLE", ("no price or exchange timestamp",))
    age = (now - exchange_ts).total_seconds()
    if age > unavailable_after_s:
        return BarQuality("UNAVAILABLE", (f"last quote {age:.0f}s old",))
    if age > stale_after_s:
        return BarQuality("DELAYED", (f"quote {age:.0f}s old (> {stale_after_s:.0f}s)",))
    return BarQuality("VALID")


def parse_kite_ts(value) -> datetime:
    """Kite candle time ('2026-10-14T09:15:00+0530' or ISO with a colon) -> aware datetime."""
    text = str(value)
    if len(text) >= 5 and text[-5] in "+-" and text[-4:].isdigit():
        text = text[:-2] + ":" + text[-2:]
    return datetime.fromisoformat(text)


def split_valid(candles: Sequence[Sequence], *, kind: str = "STOCK", interval_minutes: int = 1,
                parse=None) -> tuple[list, list[dict]]:
    """Kite-style rows ``[ts, o, h, l, c, v, (oi)]`` -> (rows to keep, rejected rows with reasons). Duplicate
    timestamps keep the last row (a re-fetch replaces); SUSPECT rows are rejected with their reasons, never kept."""
    parse = parse or parse_kite_ts
    by_ts: dict = {}
    for row in candles:
        by_ts[row[0]] = row
    kept, rejected = [], []
    prev_close = None
    prev_day = None
    for key in sorted(by_ts):
        row = by_ts[key]
        try:
            ts = parse(row[0])
            o, h, l, c, v = (row[1], row[2], row[3], row[4], row[5])
        except (ValueError, TypeError, IndexError) as exc:
            rejected.append({"row": list(row)[:7], "reasons": [f"unparseable ({type(exc).__name__})"]})
            continue
        if prev_day is not None and ts.date() != prev_day:
            prev_close = None                        # a new session may gap; jumps are judged within a day
        q = candle_quality(ts, o, h, l, c, v, interval_minutes=interval_minutes, kind=kind, prev_close=prev_close)
        if q.state == "VALID":
            kept.append(row)
            prev_close, prev_day = c, ts.date()
        else:
            rejected.append({"row": list(row)[:7], "reasons": list(q.reasons)})
    return kept, rejected


def series_report(timestamps: Iterable[datetime], *, interval_minutes: int = 1, kind: str = "STOCK") -> dict:
    """Coverage of an intraday series: sessions, missing intervals per session (INCOMPLETE when any), duplicates."""
    seen: dict = {}
    duplicates = 0
    for ts in timestamps:
        if ts in seen:
            duplicates += 1
        seen[ts] = True
    by_day: dict = {}
    for ts in seen:
        by_day.setdefault(ts.date(), set()).add(ts.hour * 60 + ts.minute)
    sessions = {}
    for day, minutes in sorted(by_day.items()):
        window = _continuous_window(day, kind)
        if window is None:
            sessions[day.isoformat()] = {"bars": len(minutes), "missing": None, "state": "UNAVAILABLE",
                                         "first_missing": ["no verified session schedule"]}
            continue
        expected = range(_minute(window[0]), _minute(window[1]), interval_minutes)
        missing = [m for m in expected if m not in minutes]
        sessions[day.isoformat()] = {"bars": len(minutes), "missing": len(missing),
                                     "state": "INCOMPLETE" if missing else "VALID",
                                     "first_missing": [f"{m // 60:02d}:{m % 60:02d}" for m in missing[:5]]}
    return {"sessions": len(sessions), "duplicates": duplicates,
            "incomplete_sessions": sum(1 for s in sessions.values() if s["state"] == "INCOMPLETE"),
            "by_session": sessions}
