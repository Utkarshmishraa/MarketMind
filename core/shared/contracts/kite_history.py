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

from datetime import date, datetime, time, timedelta
from pathlib import Path

import shared.session
from shared.contracts.engine_bars import CLOCK, SESSION_GRID, bucket_open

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


def family_reads_per_second(family: str, path: Path = LIMITS_FILE) -> float:
    """An endpoint family's target (kite_limits.yaml ``families.<family>.target_per_second``) for callers that size
    their own concurrency or planning from it: the spending and its spacing stay in market-data's limiter. Raises
    ValueError when the value is missing or not positive (never a guessed limit)."""
    import yaml
    row = ((yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}).get("families") or {}).get(family) or {}
    value = row.get("target_per_second")
    if not isinstance(value, (int, float)) or value <= 0:
        raise ValueError(f"kite_limits.yaml families.{family}.target_per_second is invalid: {value!r}")
    return float(value)


def history_reads_per_second(path: Path = LIMITS_FILE) -> float:
    """T-3187: the historical family's target (kite_limits.yaml), for a planning estimate only."""
    return family_reads_per_second("historical", path)


def load_history_complete_grace_seconds(path: Path = LIMITS_FILE) -> float:
    """Seconds after a bar's end from which it counts as complete. A missing, non-numeric or negative value is an
    error, never a guess."""
    import yaml
    value = (yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}).get("history_complete_grace_seconds")
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value < 0:
        raise ValueError(f"{path}: history_complete_grace_seconds needs a number of seconds >= 0")
    return float(value)


HISTORY_COMPLETE_GRACE_SECONDS: float = load_history_complete_grace_seconds()


# T-1976: Kite priority lanes per caller tag (kite_limits.yaml `lanes`): within one endpoint family a waiting caller of a
# higher lane takes market-data's next Kite slot first (kite_limiter.LaneGate); the budget is unchanged. Here since
# T-3289 so the read-time measures can tell a bulk read (no user's wait) from a page read without a Kite import.
LANES = ("urgent", "normal", "bulk")         # first = served first
DEFAULT_LANE = "normal"


def load_caller_lanes(path: Path = LIMITS_FILE) -> dict[str, str]:
    """caller tag -> lane from kite_limits.yaml `lanes` (T-1976; kite_limiter queues by it). A tag in two lanes, or an unknown lane, is an error."""
    import yaml
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    out: dict[str, str] = {}
    for lane, callers in (data.get("lanes") or {}).items():
        if lane not in LANES or lane == DEFAULT_LANE:
            raise ValueError(f"{path}: lanes may list only {[n for n in LANES if n != DEFAULT_LANE]}, not {lane!r}")
        for caller in callers or ():
            if str(caller) in out:
                raise ValueError(f"{path}: caller {caller!r} is in two lanes")
            out[str(caller)] = lane
    return out


CALLER_LANES = load_caller_lanes()


def lane_for(caller: str | None) -> str:
    """The Kite lane of a caller tag (X-MarketMind-Caller); any tag not listed is normal."""
    return CALLER_LANES.get(str(caller or ""), DEFAULT_LANE)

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


def known_grid_open(day: date, schedule=None) -> time | None:
    """T-3149: the anchor (shared.session.grid_open) of ``day``'s intraday buckets, or None when the day's times are not
    known: a special session still pending its circular, or no era covers the date. None means no bucket on that day:
    a resampler has nothing honest to anchor on. Every other day answers as grid_open does, whether or not it trades."""
    sched = schedule or shared.session.load()
    if sched.era_of(day) is None or day.isoformat() in sched.pending_special:
        return None
    return shared.session.grid_open(day, schedule=sched)


SESSION_GRID_MATCH, SESSION_GRID_DIFFERS = "ON_SESSION_OPEN", "OFF_SESSION_OPEN"


def session_grid_check(interval: str, opens: list[datetime], schedule=None) -> dict | None:
    """T-3149 (Muhurat Sun 8 Nov 2026 opens 14:20, off every earlier 15-minute grid; audit F5): whether the intraday bars
    Kite sent for a SPECIAL session sit on that session's open. The bars are kept as Kite sent them either way; this
    only says which grid they are on. None on any other day, or with no bar of a special session."""
    sched = schedule or shared.session.load()
    naive = sorted(naive_ist(t) for t in opens)
    day = next((t.date() for t in naive if sched.special_session(t.date()) is not None), None)
    if interval == "day" or day is None:
        return None
    opened = shared.session.grid_open(day, schedule=sched)
    bars = [t for t in naive if t.date() == day]
    anchor = datetime.combine(day, opened)
    on_grid = not (bars[0] < anchor) and all((t - anchor) % bar_step(interval) == timedelta(0) for t in bars)
    return {"day": day.isoformat(), "interval": interval, "session_open": opened.strftime("%H:%M"),
            "first_bar": bars[0].strftime("%H:%M"), "bars": len(bars),
            "verdict": SESSION_GRID_MATCH if on_grid else SESSION_GRID_DIFFERS}


def last_bar_open(interval: str, at: datetime) -> datetime:
    """Open (naive IST) of the bar that contains ``at``: intraday on the session-open grid of ``at``'s day
    (shared.session.grid_open), day bars at midnight."""
    minutes = int(bar_step(interval).total_seconds() // 60)
    return bucket_open(naive_ist(at), minutes, CLOCK if interval == "day" else SESSION_GRID)


# T-3393 (owner 12 Nov 2026): Kite's continuous futures day history, the one description shared by market-data (the read)
# and the backtest (its store). Kite Connect v3 "Historical candle data" (https://kite.trade/docs/connect/v3/historical/,
# retrieved 2026-11-12), parameter ``continuous``: "Accepts 0 or 1. Pass 1 to get continuous data"; the "Continuous data"
# section: it works for NFO and MCX futures contracts, and with a live contract's instrument_token the API returns "day"
# candle records of the same instrument's expired contracts. The page names the day interval only and states no other
# interval, no roll day and no price adjustment: CONTINUOUS_INTERVALS is ``day`` alone, and the roll basis is recorded
# as undocumented, never assumed.
CONTINUOUS_SOURCE = "KITE_CONTINUOUS"
CONTINUOUS_INTERVALS = ("day",)
CONTINUOUS_ROLL_BASIS = ("UNDOCUMENTED: Kite stitches the day candles of the live future's expired contracts; the docs "
                         "state no roll day and no back-adjustment (UNVALIDATED: prices as Kite returns them)")
CONTINUOUS_CITATION = {"url": "https://kite.trade/docs/connect/v3/historical/",
                       "title": "Historical candle data - Kite Connect 3 / API documentation (Continuous data)",
                       "retrieved": "2026-11-12"}


def continuous_label(live_token: int, live_tradingsymbol: str | None = None) -> dict:
    """The provenance every continuous futures day series carries (market-data's answer, the backtest's store meta)."""
    return {"series": CONTINUOUS_SOURCE, "interval": "day", "live_token": int(live_token),
            "live_tradingsymbol": live_tradingsymbol, "roll_basis": CONTINUOUS_ROLL_BASIS, "source": CONTINUOUS_CITATION}
