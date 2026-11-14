"""Validators for candles and quotes. See the package docstring for the state model."""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import datetime, time, timedelta
from itertools import islice
from typing import Iterable, Optional, Sequence

QUALITY_STATES = ("VALID", "DELAYED", "INCOMPLETE", "SUSPECT", "UNAVAILABLE")
# F&O stocks, NSE indices and T-3187's stocks without derivatives (config/session_schedule.yaml; that kind's one name is
# shared.contracts.minute_universe.NON_FNO_KIND)
SEGMENT_FOR_KIND = {"STOCK": "CM_CAS", "INDEX": "INDEX", "STOCK_NONCAS": "CM_NONCAS"}


def _continuous_window(day, kind: str = "STOCK") -> Optional[tuple[time, time]]:
    """[open, close) of the continuous session for ``day`` from the single effective-dated schedule (D-003; G8 #6:
    the day's own era, so Muhurat's 14:20 open is not ~305 "missing" bars from 09:15). Recorded history is judged by
    the times of the date's era (``any_day``: the bars prove the session even in a year whose holiday list is not
    verified); None when no era covers the date (callers must then say UNVERIFIED, never guess 09:15 / 15:30)."""
    import shared.session
    try:
        return shared.session.load().window(day, SEGMENT_FOR_KIND.get(kind, "CM_CAS"), any_day=True)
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


# T-2806 (5 Nov): split_valid judged a bar's close against the LAST KEPT bar, so one real level shift (IRFC 30 Jul
# 2018: 922 -> 1163 at 11:30, held to the close) or one refused print left the anchor behind and every later bar of
# the day failed. A bar is now judged against its neighbours: a close beyond MAX_JUMP_PCT from the last kept close is
# kept only when the next CONFIRM_BARS bars of the same day agree with the new level (a level shift, kept from the
# shift on); a print the following bars do not confirm is refused alone and the anchor stays. With fewer than
# CONFIRM_BARS bars after it (the tail of a fetch, the day's last bars) a jump is unconfirmed and refused, as before.
# Both values are UNCALIBRATED data-quality heuristics (settings registry data.candle_max_jump_pct,
# data.candle_confirm_bars), not exchange limits (candle_quality's docstring).
MAX_JUMP_PCT = 20.0
CONFIRM_BARS = 2


_ASK_SCHEDULE = object()   # candle_quality's default: read the day's window from the schedule


def candle_quality(ts: datetime, o, h, l, c, v, *, interval_minutes: int = 1, kind: str = "STOCK",
                   prev_close: Optional[float] = None, max_jump_pct: float = MAX_JUMP_PCT,
                   close: Optional[time] = None, session_window=_ASK_SCHEDULE) -> BarQuality:
    """One candle. SUSPECT: impossible OHLC, non-positive prices, negative volume, outside the session, misaligned
    timestamp, or a jump beyond ``max_jump_pct`` from the previous bar's close within the same day.

    T-1545: ``max_jump_pct`` (20 %) is an UNCALIBRATED data-quality heuristic (settings registry
    data.candle_max_jump_pct), NOT an exchange limit. NSE price bands do not cap moves at 20 %: futures have a dynamic
    +/-10 % band that flexes in +5, +5, +3, +3, then +2 % steps, and options have delta-based operating ranges that
    flex at 90 % of the range (NSE/FAOP/73928 consolidated circular sec. 1.6(A)-(C),
    https://nsearchives.nseindia.com/content/circulars/FAOP73928.zip, retrieved 2026-10-23). It is applied only to
    STOCK and INDEX bars (split_valid callers), never to option premiums. ``session_window``: the day's
    ``_continuous_window`` already looked up by the caller (split_valid asks once per day, T-2799), else read here."""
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
        window = _continuous_window(ts.date(), kind) if session_window is _ASK_SCHEDULE else session_window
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




def _far(a: float, b: float, pct: float) -> bool:
    return abs(a / b - 1) * 100 > pct


def _stray_print(row, prev_close, next_open, pct: float) -> Optional[str]:
    """T-2806: the open, high or low of an otherwise consistent bar that lies beyond ``pct`` from the bar's own close,
    from the previous kept close AND (when the day has one) from the next bar's open: a print no neighbour agrees with
    (PIIND's 2016-17 first bars: open/low ~100 under a close ~800, between closes ~800). Never judged without a
    previous close (a listing's first bar may open far from where it closes)."""
    if prev_close is None:
        return None
    c = row[4]
    for name, x in (("open", row[1]), ("high", row[2]), ("low", row[3])):
        if _far(x, c, pct) and _far(x, prev_close, pct) and (next_open is None or _far(x, next_open, pct)):
            return (f"{name} {x} is more than {pct:g}% from its own close ({c}), the previous close ({prev_close})"
                    + (f" and the next open ({next_open})" if next_open is not None else ""))
    return None


def _by_time(candles: Sequence[Sequence]):
    """The rows by their timestamp key, a repeated key keeping its last row (a re-fetch replaces). T-3480: rows already
    in strictly rising key order (every merged cache series) are walked as they are, with no dict of a 10-year series
    beside them; any other order goes through the dict, exactly as before."""
    try:
        rising = isinstance(candles, list) and all(
            a[0] < b[0] for a, b in zip(candles, islice(candles, 1, None)))
    except TypeError:
        rising = False
    if rising:
        return candles
    by_ts: dict = {}
    for row in candles:
        by_ts[row[0]] = row
    return [by_ts[key] for key in sorted(by_ts)]


def split_valid(candles: Sequence[Sequence], *, kind: str = "STOCK", interval_minutes: int = 1,
                parse=None, max_jump_pct: float = MAX_JUMP_PCT,
                confirm_bars: int = CONFIRM_BARS) -> tuple[list, list[dict]]:
    """Kite-style rows ``[ts, o, h, l, c, v, (oi)]`` -> (rows to keep, rejected rows with reasons). Duplicate
    timestamps keep the last row (a re-fetch replaces); SUSPECT rows are rejected with their reasons, never kept.
    Intraday bars are also judged against their neighbours (T-2806, the comment above): a stray open/high/low print
    and an unconfirmed close jump are refused alone; a confirmed level shift is kept from the shift on."""
    parse = parse or parse_kite_ts
    rejected: list[dict] = []
    sound: list = []                                  # bars that pass every check of their own
    windows: dict = {}                               # T-2799: one schedule lookup per day, not per bar
    for row in _by_time(candles):
        try:
            ts = parse(row[0])
            o, h, l, c, v = (row[1], row[2], row[3], row[4], row[5])
        except (ValueError, TypeError, IndexError) as exc:
            rejected.append({"row": list(row)[:7], "reasons": [f"unparseable ({type(exc).__name__})"]})
            continue
        day = ts.date()
        if interval_minutes < 1440 and day not in windows:
            windows[day] = _continuous_window(day, kind)
        q = candle_quality(ts, o, h, l, c, v, interval_minutes=interval_minutes, kind=kind,
                           session_window=windows.get(day))
        if q.state == "VALID":
            sound.append(row)
        else:
            rejected.append({"row": list(row)[:7], "reasons": list(q.reasons)})
    if interval_minutes >= 1440:
        return sound, rejected                        # one bar per session: a gap between sessions is not judged
    kept: list = []
    prev_close = None                                 # the last kept close (the previous session's at a day's start)
    for i, row in enumerate(sound):
        nxt = sound[i + 1] if i + 1 < len(sound) else None
        reason = _stray_print(row, prev_close, nxt[1] if nxt is not None else None, max_jump_pct)
        if reason is None and prev_close is not None and _far(row[4], prev_close, max_jump_pct):
            ahead = sound[i + 1:i + 1 + confirm_bars]
            if len(ahead) < confirm_bars or any(_far(r[4], row[4], max_jump_pct) for r in ahead):
                reason = (f"close moved {abs(row[4] / prev_close - 1) * 100:.1f}% from the previous close and the "
                          f"next {confirm_bars} bars do not confirm the new level")
        if reason:
            rejected.append({"row": list(row)[:7], "reasons": [reason]})
            continue
        kept.append(row)
        prev_close = row[4]
    return kept, rejected


# T-1741 (24 Oct audit, docs/designs/backtest-data-freshness.md 1.3; moved here from backtest/tools/fetch_minute_history
# by T-2799 so the minute archive and the backtest's night cache keep index bars by the same rule): Kite serves index
# minutes 09:15-15:29, but the INDEX window ends at 15:15 in the CAS era (the CAS-stock part of an index freezes then,
# NSE/CMTR/73362 sec. 6.5.2; its non-CAS members trade to the CM_NONCAS close). Index bars are kept to this anchor.
INDEX_BAR_END = "CM_NONCAS.close"


def keep_index_tail(refused: list[dict], kind: str) -> tuple[list, list[dict]]:
    """(rows to keep, rows still refused) of split_valid's refusals: an INDEX bar refused ONLY for lying after the
    INDEX close but before ``INDEX_BAR_END`` of its day is kept (every other check passed); anything else stays
    refused. Stocks: nothing is kept."""
    if kind != "INDEX":
        return [], refused
    import shared.session
    kept, still = [], []
    for item in refused:
        reasons, row = item.get("reasons") or [], item.get("row") or []
        try:
            ts = parse_kite_ts(row[0]).astimezone(shared.session.IST)
            end = shared.session.resolve_time(INDEX_BAR_END, ts.date())
        except (ValueError, TypeError, IndexError):
            still.append(item)
            continue
        if (len(reasons) == 1 and reasons[0].startswith("outside the session") and end is not None
                and ts.time().replace(tzinfo=None) < end):
            kept.append(row)
        else:
            still.append(item)
    return kept, still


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
