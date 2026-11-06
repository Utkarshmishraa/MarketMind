"""Kite historical candles: the most calendar days asked in ONE request, by interval (T-1548, 24 Oct 2026), and when a
just-closed bar counts as complete (T-2166, 29 Oct 2026).

The one place of this cap is core/config/kite_limits.yaml ``history_max_days``; this module is its one reader, shared by
the server's live-chart pager (chart_history_service) and backtest/tools/fetch_history.py. The other fetchers keep
smaller chunk sizes of their own, checked against it (ideas/tests/test_t1548_kite_history_cap.py).
UNVALIDATED: Kite publishes no per-request cap (https://kite.trade/docs/connect/v3/historical/, retrieved 2026-10-24);
the values come from Kite's error text as reported on the Kite forum (secondary), see the yaml.

T-2166: ``HISTORY_COMPLETE_GRACE_SECONDS`` (kite_limits.yaml ``history_complete_grace_seconds``, UNCALIBRATED) is the one
margin after a bar's end from which it counts as complete: market-data stores it (market_data/history_days.py) and
the decisions bar cache counts it as answered (ideas/ideas/barcache.py). Before, each had its own 10 s literal.
No network, no Kite call, no service imports (shared.session only: IST and the bar grid's anchor).
"""
from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path

import shared.session

LIMITS_FILE = Path(__file__).resolve().parents[2] / "config" / "kite_limits.yaml"
HISTORY_INTERVALS = ("minute", "3minute", "5minute", "10minute", "15minute", "30minute", "60minute", "day")


def load_history_max_days(path: Path = LIMITS_FILE) -> dict[str, int]:
    """interval -> days. Every Kite interval needs a positive whole number; a missing or malformed block is an error,
    never a guess."""
    import yaml
    days = (yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}).get("history_max_days") or {}
    if set(days) != set(HISTORY_INTERVALS) or any(type(v) is not int or v <= 0 for v in days.values()):
        raise ValueError(f"{path}: history_max_days needs a positive whole number for each of {HISTORY_INTERVALS}")
    return {name: days[name] for name in HISTORY_INTERVALS}


HISTORY_MAX_DAYS: dict[str, int] = load_history_max_days()


def load_history_complete_grace_seconds(path: Path = LIMITS_FILE) -> float:
    """Seconds after a bar's end from which it counts as complete. A missing, non-numeric or negative value is an
    error, never a guess."""
    import yaml
    value = (yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}).get("history_complete_grace_seconds")
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value < 0:
        raise ValueError(f"{path}: history_complete_grace_seconds needs a number of seconds >= 0")
    return float(value)


HISTORY_COMPLETE_GRACE_SECONDS: float = load_history_complete_grace_seconds()


# T-2636: the one "did Kite re-adjust this candle" rule (corporate action: Kite rewrites past OHLC, Zerodha support
# "Why does the OHLC of historical data on the Kite charts sometimes not match the records updated in NSE or BSE?",
# https://support.zerodha.com/category/trading-and-markets/kite-web-and-mobile/charts/articles/kite-charts-not-matching-as-per-the-records-in-nse-or-bse,
# retrieved 2026-11-01; WHEN Kite applies it is not documented there, nor on https://kite.trade/docs/connect/v3/historical/,
# retrieved 2026-11-01). Shared by market-data's held days (history_days.recheck) and the server chart's display cache.
# Relative tolerance: two reads of one completed candle from one source are otherwise identical (float noise only;
# a technical bound, no trading value).
READJUST_TOLERANCE = 1e-4


def close_moved(old, new, tol: float = READJUST_TOLERANCE) -> bool:
    """True when a completed candle's close ``new`` differs from the held ``old`` by more than ``tol`` (relative)."""
    try:
        old, new = float(old), float(new)
    except (TypeError, ValueError):
        return False
    return bool(new) and abs(new - old) > tol * abs(new)


def candle_readjusted(old: list, new: list, tol: float = READJUST_TOLERANCE) -> bool:
    """T-2053: two reads of one Kite candle ``[ts, open, high, low, close, ...]`` show a re-adjustment only when the open
    moved with the close: an adjustment rewrites the whole bar, while the evening's day candle is later corrected in close
    and volume alone (measured on the 6 Nov 2026 volume copy, backtest/day vs universe/day, 26 Oct-5 Nov: 375 of 6,696 bars
    had another close, 366 of them the same open)."""
    return close_moved(old[4], new[4], tol) and close_moved(old[1], new[1], tol)


# T-820 / T-2798: how far back a history fetcher re-reads candles it already stores, so a re-adjustment shows up as a
# moved close on a completed stored session. Calendar days (a technical choice, no trading value). Shared by the
# backtest's night fetch (backtest/core/data.py) and the minute archive (backtest/tools/fetch_minute_history.py).
READJUST_OVERLAP_DAYS = 7


def moved_closes(stored: list, fresh: list, tol: float = READJUST_TOLERANCE) -> list[str]:
    """T-2798: the one re-adjust detector for Kite candle rows ``[ts, open, high, low, close, ...]``: every candle in
    both lists whose close moved (``close_moved``), as "<ts> <old>-><new>". The stored list's newest session is
    excluded: it may be a partial or provisional day legitimately read again. [] = consistent."""
    if not stored:
        return []
    last_day = max(str(r[0])[:10] for r in stored)
    old = {str(r[0]): r[4] for r in stored if str(r[0])[:10] < last_day and len(r) > 4}
    out = []
    for r in fresh:
        o, c = old.get(str(r[0])), (r[4] if len(r) > 4 else None)
        if o is not None and c is not None and close_moved(o, c, tol):
            out.append(f"{r[0]} {o:g}->{c:g}")
    return out


# T-2995: the one intraday bar grid of a Kite history read (moved from market_data/history_days.py, which imports it):
# market-data's day-piece cache serves a window only when its ``from`` is a bar open (edges_are_clear), so a reader
# that pages from an arbitrary instant (the server chart: ``now`` minus the page cap) starts its read at
# last_bar_open(from) on the same grid.


def naive_ist(value: datetime) -> datetime:
    return value.astimezone(shared.session.IST).replace(tzinfo=None) if value.tzinfo else value


def bar_step(interval: str) -> timedelta:
    """The length of one bar of ``interval``."""
    if interval == "day":
        return timedelta(days=1)
    if interval not in HISTORY_INTERVALS:
        raise ValueError(f"unknown Kite interval {interval!r}")
    return timedelta(minutes=int(interval[:-len("minute")] or 1))


def last_bar_open(interval: str, at: datetime) -> datetime:
    """Open (naive IST) of the bar that contains ``at``: intraday on the session-open grid of ``at``'s day
    (shared.session.grid_open), day bars at midnight."""
    at = naive_ist(at)
    if interval == "day":
        return at.replace(hour=0, minute=0, second=0, microsecond=0)
    opened = shared.session.grid_open(at.date())
    anchor = at.replace(hour=opened.hour, minute=opened.minute, second=0, microsecond=0)
    step = bar_step(interval)
    return anchor + step * ((at - anchor) // step)
