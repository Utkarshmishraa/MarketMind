"""Tick -> 1-minute bars -> 5m/15m/60m bars (design section 3.5). Pure, no I/O, no third-party packages.

Rules (all from the design):
* time base is the exchange timestamp (fallback: receive time, counted in ``no_exchange_ts``);
* a 1m bar is CLOSED when a tick of a later minute arrives or ``flush(now)`` passes minute end + grace;
  ticks older than the closed watermark are dropped and counted (``late_ticks``), never merged (no repainting);
* 1m volume = delta of the cumulative day volume. A decrease on the first tick of a NEW session day is a reset (the
  new cumulative value is the delta); a decrease mid-session is a feed glitch (E-005): delta 0, the baseline is kept
  (never lowered), counted in ``volume_resets``/``volume_glitches`` and logged, so no day-sized volume spike;
* T-3000: the first bar follows Kite's minute candle: the day's last pre-open tick gives the bar's open (the auction
  price) and the volume baseline (the auction quantity stays out of the bar). A tick at or after the continuous close
  (closing auction, post-close) is ignored for volume, so closing-auction quantity is in no continuous bar (Kite's
  minute history leaves it out too). Rule and sources: the T-2068 and T-3000 comments below;
* minutes without ticks produce no bar (Kite history omits them too);
* higher timeframes are aggregated from CLOSED 1m bars only, anchored at 09:15 IST; 60m buckets are
  09:15, 10:15 ... 14:15 and, before 3 Aug 2026, a 15-minute 15:15 bucket (the same as Kite's ``60minute``); every
  bucket is clipped at the day's continuous close from the session schedule (15:15 in the closing-auction era).
"""
from __future__ import annotations

import logging
from collections import deque
from dataclasses import dataclass, field
from datetime import date, datetime, time as dtime, timedelta, timezone
from typing import Dict, Iterable, List, NamedTuple, Optional, Sequence, Tuple

from functools import lru_cache
from itertools import groupby

import shared.session
from shared.contracts.engine_bars import bucket_open, resample

from .types import Bar, Tick
from .telemetry import emitter

log = logging.getLogger("collector.bars")

IST = timezone(timedelta(hours=5, minutes=30), "IST")
UTC = timezone.utc
# Bucket GRID of the 5m/15m/60m bars (Kite stamps intraday candles on a 09:15 IST grid on a regular session). NOT the
# session open: the open is the schedule's (``session_open_at``). T-4121: the grid is the session owner's
# (shared.session.bar_grid_anchor: the REGULAR era's continuous open of the date, a special session left out), never a
# literal here. Audit F5 (24 Oct 2026): whether Kite anchors the 15m/60m candles of a special session that opens off
# this grid (Muhurat Sun 8 Nov 2026, continuous from 14:20) at 09:15 or at 14:20 is UNVERIFIED (no Kite/NSE document
# found); the grid stays the regular one until a primary source says otherwise. On such a day the first bucket that
# starts before the open is incomplete and never becomes a closed bar (``_combine``), and ``grid_note`` reports it on
# /health, so it is never a silent wrong bar.
# T-3248: that grid is the one resampler's explicit anchor (shared.contracts.engine_bars, T-2988), one IST instant per
# date (``bucket_grid``); every bucket length (5, 15, 60) divides a day, and no bucket spans two dates.
# T-360: the continuous-session END is NOT a constant: it comes from config/session_schedule.yaml for the bar's date
# (09:15-15:30 before 3 Aug 2026; 09:15-15:15 for F&O stocks and the published index from then on: closing auction).
SEGMENT = "CM_CAS"                       # engine universe: F&O stocks; indices share the same continuous window
ONE_MIN = timedelta(minutes=1)
_SCHEDULE: list = []


def use_schedule(schedule) -> None:
    """Install a schedule (tests: a fake one); None reloads the configured file."""
    _SCHEDULE[:] = [schedule] if schedule is not None else []
    session_window.cache_clear()
    bucket_grid.cache_clear()


def current_schedule():
    if not _SCHEDULE:
        _SCHEDULE.append(shared.session.load())
    return _SCHEDULE[0]


_schedule = current_schedule


@lru_cache(maxsize=2048)
def session_window(day: date, segment: str = SEGMENT) -> Optional[Tuple[dtime, dtime]]:
    """[open, close) of continuous trading on ``day`` from the schedule; None when no era covers the day."""
    return _schedule().window(day, segment)


TF_MINUTES = {"5m": 5, "15m": 15, "60m": 60}


@lru_cache(maxsize=2048)
def bucket_grid(day: date) -> datetime:
    """T-4121: the IST instant ``day``'s 5m / 15m / 60m buckets count from (shared.session.bar_grid_anchor of the
    installed schedule: 09:15 IST in every era so far)."""
    return datetime.combine(day, shared.session.bar_grid_anchor(day, schedule=_schedule()), IST)


def session_open_at(day: date, segment: str = SEGMENT) -> Optional[datetime]:
    """IST datetime of the continuous-session open on ``day`` from the schedule (a served special session uses its own
    windows: Muhurat 8 Nov 2026 = 14:20). None when no era covers the day: callers fail closed (no opening range, no
    relative volume, no fetch)."""
    w = session_window(day, segment)
    return datetime.combine(day, w[0], IST) if w else None


def grid_note(day: date) -> Optional[dict]:
    """None when the day's open lies on the bucket grid of every timeframe (every regular session so far). Otherwise
    which timeframes' first bucket starts before the open (that bucket is incomplete and never a closed bar) and the
    open question (audit F5), for /health."""
    opened = session_open_at(day)
    if opened is None:
        return None
    off = int((opened - bucket_grid(day)).total_seconds() // 60)
    off_grid = [tf for tf, n in TF_MINUTES.items() if off % n]
    if not off_grid:
        return None
    return {"day": day.isoformat(), "open": opened.strftime("%H:%M"), "off_grid": off_grid,
            "first_bucket": "incomplete, not used",
            "unverified": "Kite candle anchoring of this session (09:15 grid or the session open) is not documented"}


_emit = emitter(log)

# T-2068 (read 29 Oct 2026; NSE texts, as copied in the October audit). In the call auctions the
# exchange disseminates INDICATIVE values, not trades: "Indicative equilibrium price of the security and indicative
# tradable quantity at that price", and the order-book total buy / sell quantities "as per current practice ... in
# pre-open session" (NSE/CMTR/73362 sec. 6.1-6.2, https://nsearchives.nseindia.com/content/circulars/CMTR73362.pdf;
# NSE CAS FAQ Q28, annexure of NSE/CMTR/74466, https://nsearchives.nseindia.com/content/circulars/CMTR74466.zip).
# Kite's tick volume is "Volume traded for the day" (https://kite.trade/docs/connect/v3/websocket/). So a cumulative
# value seen inside an auction phase may rise and fall (26 Oct: 543 'volume_glitch' lines in the pre-open; LT
# 1,112,179 -> 32,017 in the closing auction) and is never a baseline. Attribution, measured on Kite's history
# (the October audit, finding E-003, 14,271 stock symbol-days): the day
# open equals the first 1m open on every day (the pre-open equilibrium price opens the first continuous bar) and
# before 3 Aug 2026 the 1m volumes add up to the day volume (median shortfall 0.27%), so the opening auction's matched
# quantity sits in the first continuous bar; since the closing auction the 1m bars miss its volume (median shortfall
# 2.26%). The phase times come only from the session schedule. A tick at or after the continuous close is ignored for
# volume.
# T-3000 (6 Nov 2026) replaces T-2068's opening rule, which held on Kite's history before 3 Aug 2026 and no longer does.
# The source is the broker's own candle, the one the ideas and the backtest read (Kite historical 1-minute data, 4 and 5
# Nov 2026, against the recorded tick tape, local-data/reviews/2026-11-06-market-data-trace.txt): on 218 of 218 stocks
# on both days the 09:15 candle opens at the last pre-open tick's price and its volume is the day volume minus that
# tick's quantity (replayed through this builder: open 218 of 218, volume exact on 217 and 218 of 218); the 3 indices
# open at their last pre-open value too. Index futures follow the same rule, UNVERIFIED: no Kite future candle is on
# disk to compare with. Quantities earlier in the
# phase rise and fall (indicative, above), so only the LAST pre-open tick counts. Rule: that tick sets the baseline and
# the open of a bar at the session's open minute; no matched quantity (0) means no auction open; a first continuous
# day volume below the baseline shows the quantity was still indicative, and the day then starts at 0.


def to_ist(dt: datetime) -> datetime:
    """tz-aware -> IST; a naive value is taken as host-local time (what KiteTicker produces)."""
    if dt.tzinfo is None:
        dt = dt.astimezone(UTC)
    return dt.astimezone(IST)


def minute_floor(dt_ist: datetime) -> datetime:
    return dt_ist.replace(second=0, microsecond=0)


def in_session(ts_ist: datetime, segment: str = SEGMENT) -> bool:
    """Continuous session of that date's schedule era. Closing-auction minutes (CAS era, 15:15-15:35) are NOT
    continuous trading: those bars (and the frozen index bars, and the 15:29 index bar that carries the official close
    published after 15:30) never enter the engine. No schedule row -> False (fail closed)."""
    w = session_window(ts_ist.date(), segment)
    if w is None:
        return False
    t = ts_ist.timetz().replace(tzinfo=None)
    return w[0] <= t < w[1]


# --- bucket arithmetic (T-3248: the grid is shared.contracts.engine_bars'; the clip at the close is the collector's) --
def tf_open(ts_open: datetime, tf: str) -> datetime:
    """Open (IST) of the tf bucket holding the 1m bar that opens at ``ts_open``, on its date's grid (``bucket_grid``)."""
    at = to_ist(ts_open)
    return bucket_open(at, TF_MINUTES[tf], bucket_grid(at.date()))


def clipped_end(start: datetime, tf: str) -> datetime:
    """End of the tf bucket opening at ``start``, clipped at the day's continuous close (the schedule, T-360)."""
    end = start + timedelta(minutes=TF_MINUTES[tf])
    w = session_window(start.date())
    if w is None:
        return end
    close = start.replace(hour=w[1].hour, minute=w[1].minute, second=0, microsecond=0)
    return min(end, close)


def _merge_source(sources: Iterable[str]) -> str:
    s = set(sources)
    if s == {"TICKS"}:
        return "TICKS"
    if "HIST_BACKFILL" in s:
        return "HIST_BACKFILL"
    return "HIST" if "HIST" in s else "TICKS"


def _combine(symbol: str, tf: str, start: datetime, group: Sequence[Bar]) -> Bar:
    expected = int((clipped_end(start, tf) - start) / ONE_MIN)
    complete = (len(group) == expected and all(
        b.complete and to_ist(b.ts_open) == start + i * ONE_MIN for i, b in enumerate(group)))
    return Bar(symbol=symbol, tf=tf, ts_open=start, o=group[0].o, h=max(b.h for b in group),
               l=min(b.l for b in group), c=group[-1].c, v=sum(b.v for b in group),
               source=_merge_source(b.source for b in group), n_ticks=sum(b.n_ticks for b in group),
               complete=complete)


def resample_by_day(rows: Sequence["_Row"], minutes: int) -> list:
    """The one resampler (shared.contracts.engine_bars.resample) over rows already in time order, each date on its own
    grid (``bucket_grid``, T-4121); oldest first, as ``resample``."""
    out: list = []
    for day, group in groupby(rows, key=lambda r: r.open_time.date()):
        out += resample(list(group), minutes, bucket_grid(day))
    return out


def aggregate(bars_1m: Sequence[Bar], tf: str, include_partial: bool = False) -> List[Bar]:
    """1m -> tf bars (09:15-anchored, Kite compatible) through the one resampler (T-3248). The input need not be sorted;
    duplicates by ``ts_open`` keep the last one given. A completed bucket requires every closed minute from its start
    through its end clipped at the close (``_combine``). Incomplete buckets are returned only with ``include_partial``
    and carry ``complete=False``. Bars outside the day's continuous session (schedule, T-360) are ignored."""
    if tf not in TF_MINUTES:
        raise ValueError(f"unsupported timeframe {tf!r}")
    by_open: Dict[datetime, Bar] = {}
    for b in bars_1m:
        ts = to_ist(b.ts_open)
        if in_session(ts):
            by_open[ts] = b
    out: List[Bar] = []
    for bucket in resample_by_day([_Row(b, ts) for ts, b in sorted(by_open.items())], TF_MINUTES[tf]):
        group = [r.bar for r in bucket.rows]
        combined = _combine(group[0].symbol, tf, bucket.at, group)
        if combined.complete or include_partial:
            out.append(combined)
    return out


class _Row(NamedTuple):
    """A collector Bar in the resampler's row shape (open_time and OHLCV names); ``bar`` is folded by ``_combine``."""
    bar: Bar
    open_time: datetime

    @property
    def open(self): return self.bar.o

    @property
    def high(self): return self.bar.h

    @property
    def low(self): return self.bar.l

    @property
    def close(self): return self.bar.c

    @property
    def volume(self): return self.bar.v


# --- tick -> 1m ------------------------------------------------------------------------------
@dataclass
class _Open:
    minute: datetime
    o: float
    h: float
    l: float
    c: float
    v: int = 0
    n: int = 0
    first_ts: Optional[datetime] = None
    last_ts: Optional[datetime] = None


@dataclass(frozen=True)
class _Auction:
    """The day's last pre-open tick, waiting for the day's first continuous tick (T-3000)."""
    day: date
    ts: datetime
    open_price: Optional[float]                          # None: no matched quantity, the first trade opens the bar


class BarBuilder:
    """Builds closed 1-minute bars for one symbol from its ticks (arrival order)."""

    def __init__(self, symbol: str, grace_s: float = 2, segment: str = SEGMENT):
        self.symbol = symbol
        self.segment = segment                           # T-1552: a leased option contract builds on the FO session
        self.grace = timedelta(seconds=grace_s)
        self.late_ticks = 0
        self.no_exchange_ts = 0
        self.out_of_session = 0
        self.volume_resets = 0
        self._open: Optional[_Open] = None
        self._watermark: Optional[datetime] = None      # minute (IST) of the latest closed bar
        self.volume_glitches = 0                         # mid-session decreases of the cumulative volume (E-005)
        self._last_cum: Optional[int] = None
        self._last_cum_day: Optional[date] = None        # IST session date of the tick that set ``_last_cum``
        self._auction: Optional[_Auction] = None         # T-3000: None once the day's continuous session has started
        self.last_tick_ts: Optional[datetime] = None    # UTC, newest accepted tick time

    def _tick_time(self, t: Tick) -> datetime:
        if t.ts_exchange is not None:
            return to_ist(t.ts_exchange)
        self.no_exchange_ts += 1
        return to_ist(t.ts_recv)

    def _before_open(self, ts: datetime) -> bool:
        """The tick lies before the day's continuous open (pre-open call auction) by the session schedule."""
        w = session_window(ts.date(), self.segment)
        return w is not None and ts.timetz().replace(tzinfo=None) < w[0]

    def _start_day(self, day: date) -> None:
        """The first pre-open tick of ``day`` replaces the previous day's baseline: a genuine day reset, never a feed
        glitch."""
        if self._last_cum_day == day:
            return
        if self._last_cum is not None:
            self.volume_resets += 1               # the previous day's baseline is replaced: a genuine day reset
            if self.volume_resets == 1:
                _emit("volume_reset", symbol=self.symbol, previous=self._last_cum, value=0)
        self._last_cum, self._last_cum_day = 0, day

    def _at_open(self, minute: datetime) -> bool:
        w = session_window(minute.date(), self.segment)
        return w is not None and minute.timetz().replace(tzinfo=None) == w[0]

    def _continuous_started(self, day: date) -> bool:
        return ((self._open is not None and self._open.minute.date() == day)
                or (self._watermark is not None and self._watermark.date() == day))

    def _note_auction(self, ts: datetime, t: Tick) -> None:
        """T-3000: the latest pre-open tick is the auction's so far. A pre-open tick arriving after the day's first
        continuous tick changes nothing (the baseline is in use)."""
        day = ts.date()
        if self._continuous_started(day):
            return
        cum = t.volume_cum
        if cum is not None:
            self._start_day(day)
            self._last_cum = cum                         # may fall: indicative quantities are never a high-water mark
        self._auction = _Auction(day, ts, t.ltp if cum is None or cum > 0 else None)

    def _first_continuous(self, ts: datetime, t: Tick) -> Optional[_Auction]:
        """The waiting auction when ``t`` is the first continuous tick of its day; its quantity then becomes a checked
        baseline (a lower day volume: the quantity was still indicative, the day starts at 0)."""
        auction, self._auction = self._auction, None
        if auction is None or auction.day != ts.date():
            return None
        if t.volume_cum is not None and self._last_cum is not None and t.volume_cum < self._last_cum:
            self._last_cum = 0
        return auction

    def _volume_delta(self, cum: Optional[int], day: Optional[date] = None) -> int:
        """Volume traded since the previous accepted tick; never larger than the cumulative jump."""
        if cum is None:
            return 0
        prev = self._last_cum
        prev_day = self._last_cum_day
        if prev is None:
            self._last_cum, self._last_cum_day = cum, day
            return 0                       # first tick seen: nothing is known about earlier volume
        if cum < prev:
            self.volume_resets += 1
            if day is not None and prev_day is not None and day != prev_day:
                # Genuine reset: first tick of a new session day (design 3.5: baseline 0).
                self._last_cum, self._last_cum_day = cum, day
                if self.volume_resets == 1:
                    _emit("volume_reset", symbol=self.symbol, previous=prev, value=cum)
                return cum
            # E-005: mid-session decrease = feed glitch. Delta 0 and the baseline stays at ``prev`` (never lowered),
            # so the next good tick's delta is measured against the real high-water mark, not a day-sized jump.
            self.volume_glitches += 1
            if self.volume_glitches == 1 or self.volume_glitches % 100 == 0:
                _emit("volume_glitch", symbol=self.symbol, previous=prev, value=cum, count=self.volume_glitches)
            return 0
        self._last_cum, self._last_cum_day = cum, day
        return cum - prev

    def _close(self) -> Bar:
        o = self._open
        assert o is not None
        bar = Bar(self.symbol, "1m", o.minute, o.o, o.h, o.l, o.c, o.v, "TICKS", o.n)
        self._watermark = o.minute
        self._open = None
        return bar

    def on_tick(self, t: Tick) -> List[Bar]:
        ts = self._tick_time(t)
        if not in_session(ts, self.segment):
            self.out_of_session += 1
            if self._before_open(ts):
                self._note_auction(ts, t)
            return []
        auction = self._first_continuous(ts, t) if self._auction is not None else None
        minute = minute_floor(ts)
        closed: List[Bar] = []
        if self._open is not None and minute > self._open.minute:
            closed.append(self._close())
        if self._watermark is not None and minute <= self._watermark:
            # Late: the bar is closed and immutable. The cumulative baseline is NOT advanced, so this
            # tick's volume lands in the next bar's delta instead of being lost or read as a reset.
            self.late_ticks += 1
            return closed
        delta = self._volume_delta(t.volume_cum, ts.date())
        o = self._open
        if o is None:
            self._open = _Open(minute, t.ltp, t.ltp, t.ltp, t.ltp, delta, 1, ts, ts)
            if auction is not None and auction.open_price is not None and self._at_open(minute):
                price = auction.open_price
                self._open.o, self._open.first_ts = price, auction.ts
                self._open.h, self._open.l = max(price, t.ltp), min(price, t.ltp)
        else:
            o.h = max(o.h, t.ltp)
            o.l = min(o.l, t.ltp)
            if o.first_ts is None or ts < o.first_ts:
                o.o, o.first_ts = t.ltp, ts
            if o.last_ts is None or ts >= o.last_ts:
                o.c, o.last_ts = t.ltp, ts
            o.v += delta
            o.n += 1
        self.last_tick_ts = t.ts_recv
        return closed

    def flush(self, now_exchange: datetime) -> List[Bar]:
        """Close the open bar when ``now`` is past its minute end + grace."""
        if self._open is None:
            return []
        if to_ist(now_exchange) >= self._open.minute + ONE_MIN + self.grace:
            return [self._close()]
        return []

    @property
    def open_minute(self) -> Optional[datetime]:
        return self._open.minute if self._open else None

    @property
    def watermark(self) -> Optional[datetime]:
        return self._watermark


# --- timeframe stack -------------------------------------------------------------------------
class TimeframeStack:
    """Per-symbol closed-bar series for 1m/5m/15m/60m. ``add_1m`` takes CLOSED 1m bars only."""

    def __init__(self, symbol: str, caps: Optional[Dict[str, int]] = None):
        self.symbol = symbol
        caps = dict(caps or {})
        self.caps = {tf: int(caps.get(tf, d)) for tf, d in (("1m", 500), ("5m", 700), ("15m", 700), ("60m", 700))}
        self._series: Dict[str, deque] = {tf: deque(maxlen=n) for tf, n in self.caps.items()}
        self._pending: Dict[str, List[Bar]] = {tf: [] for tf in TF_MINUTES}
        self._last_1m: Optional[datetime] = None
        self.duplicates = 0
        self.incomplete_buckets = {tf: 0 for tf in TF_MINUTES}

    def series(self, tf: str) -> List[Bar]:
        return list(self._series[tf])

    def pending(self, tf: str) -> List[Bar]:
        return list(self._pending[tf])

    def seed(self, bars_1m: Sequence[Bar]) -> None:
        """Replace all state with history. Memory stays bounded: only ``caps`` bars per timeframe are
        kept and the open (incomplete) bucket of each timeframe is resumed from the tail 1m bars."""
        ordered = {}
        for b in bars_1m:
            ts = to_ist(b.ts_open)
            if in_session(ts):
                ordered[ts] = b
        bars = [ordered[k] for k in sorted(ordered)]
        self._series = {tf: deque(maxlen=n) for tf, n in self.caps.items()}
        self._pending = {tf: [] for tf in TF_MINUTES}
        self._last_1m = None
        self._series["1m"].extend(bars[-self.caps["1m"]:])
        if bars:
            self._last_1m = to_ist(bars[-1].ts_open)
        for tf in TF_MINUTES:
            full = aggregate(bars, tf, include_partial=False)
            self._series[tf].extend(full[-self.caps[tf]:])
            # resume the open bucket: 1m bars after the last complete bucket's end
            if bars:
                last_done_end = None
                if full:
                    last_done_end = clipped_end(to_ist(full[-1].ts_open), tf)
                latest_start = tf_open(bars[-1].ts_open, tf)
                tail = [b for b in bars if tf_open(b.ts_open, tf) == latest_start
                        and (last_done_end is None or to_ist(b.ts_open) >= last_done_end)]
                self._pending[tf] = tail

    def add_1m(self, bar: Bar) -> Dict[str, List[Bar]]:
        """Returns the newly CLOSED 5m/15m/60m bars (empty lists when none)."""
        ts = to_ist(bar.ts_open)
        out: Dict[str, List[Bar]] = {tf: [] for tf in TF_MINUTES}
        if not in_session(ts):
            return out
        if self._last_1m is not None and ts <= self._last_1m:
            self.duplicates += 1                        # replayed/duplicate minute: ignored, never re-aggregated
            return out
        self._last_1m = ts
        self._series["1m"].append(bar)
        for tf in TF_MINUTES:
            start = tf_open(ts, tf)
            pend = self._pending[tf]
            if pend and tf_open(pend[0].ts_open, tf) != start:
                self._finish(tf, pend, out)
                pend = self._pending[tf]
            pend.append(bar)
            if ts + ONE_MIN >= clipped_end(start, tf):
                self._finish(tf, pend, out)
        return out

    def flush(self, now_exchange: datetime, grace_s: float = 2) -> Dict[str, List[Bar]]:
        """Close buckets whose end + grace has passed even though their last 1m slot had no ticks."""
        out: Dict[str, List[Bar]] = {tf: [] for tf in TF_MINUTES}
        now = to_ist(now_exchange)
        for tf in TF_MINUTES:
            pend = self._pending[tf]
            if pend and now >= clipped_end(tf_open(pend[0].ts_open, tf), tf) + timedelta(seconds=grace_s):
                self._finish(tf, pend, out)
        return out

    def _finish(self, tf: str, pend: List[Bar], out: Dict[str, List[Bar]]) -> None:
        start = tf_open(pend[0].ts_open, tf)
        bar = _combine(self.symbol, tf, start, pend)
        if bar.complete:
            self._series[tf].append(bar)
            out[tf].append(bar)
        else:
            self.incomplete_buckets[tf] += 1
            _emit("incomplete_bucket", symbol=self.symbol, tf=tf, ts_open=start.isoformat(),
                  minutes=len(pend))
        self._pending[tf] = []


# --- previous-day close ----------------------------------------------------------------------
def check_pdc(tick_pdc: Optional[float], stored_close: Optional[float], warn_pct: float = 0.3
              ) -> Tuple[Optional[float], Optional[float]]:
    """(pdc, mismatch_pct). PDC is the OFFICIAL previous close only: the tick's ``prev_close`` (Kite ``ohlc.close``),
    T-360 / E-003. The last stored 1m close is never a substitute: the official close was a 30-minute VWAP before
    3 Aug 2026 and is the closing-auction price since (15.1 / 38.9 percent of days differed by >0.3 percent). A missing
    tick value gives None (the pdc condition reports 'previous day close unavailable' and fails closed). A deviation
    from the stored 1m close above ``warn_pct`` is returned as ``mismatch_pct``; pure, the caller reports it once
    (T-1993: this function's own INFO line doubled the service's line for every symbol at each start)."""
    if tick_pdc is None or tick_pdc <= 0:
        return None, None
    if stored_close and stored_close > 0:
        pct = abs(tick_pdc - stored_close) / stored_close * 100.0
        if pct > warn_pct:
            return tick_pdc, pct
    return tick_pdc, None


def last_close_before(bars_1m: Sequence[Bar], day: date) -> Optional[float]:
    """Close of the last 1m bar of the latest session before ``day`` (PDC cross-check source)."""
    best: Optional[Tuple[datetime, float]] = None
    for b in bars_1m:
        ts = to_ist(b.ts_open)
        if ts.date() < day and (best is None or ts > best[0]):
            best = (ts, b.c)
    return best[1] if best else None


# --- reconciliation with Kite historical 1m candles -----------------------------------------
@dataclass
class Reconciliation:
    matched: int = 0
    replace: List[Bar] = field(default_factory=list)       # HIST bars that disagree with the live ones
    backfill: List[Bar] = field(default_factory=list)      # HIST_BACKFILL bars missing from the live series
    mismatches: List[Tuple[Bar, Bar, str]] = field(default_factory=list)   # (live, hist, reason)


def _pct_diff(a: float, b: float) -> float:
    if b == 0:
        return 0.0 if a == 0 else float("inf")
    return abs(a - b) / abs(b) * 100.0


def reconcile(live: Sequence[Bar], hist: Sequence[Bar], tolerance_pct: float = 0.05,
              volume_tolerance_pct: float = 2.0, upto: Optional[datetime] = None) -> Reconciliation:
    """Compare live 1m bars with Kite historical 1m candles (pure; the REST fetch is the caller's).
    Only minutes present in ``hist`` and strictly before ``upto`` (exclusive; default: all) are judged.
    Differences above tolerance on o/h/l/c (percent) or on volume (percent, only when the historical
    volume is positive) -> ``replace`` (stored with source=HIST); minutes absent live -> ``backfill``
    (source=HIST_BACKFILL). Live minutes absent from history are left alone."""
    live_by = {to_ist(b.ts_open): b for b in live}
    res = Reconciliation()
    limit = to_ist(upto) if upto is not None else None
    for h in sorted(hist, key=lambda b: to_ist(b.ts_open)):
        ts = to_ist(h.ts_open)
        if (limit is not None and ts >= limit) or not in_session(ts):
            continue
        lv = live_by.get(ts)
        if lv is None:
            res.backfill.append(Bar(h.symbol, "1m", ts, h.o, h.h, h.l, h.c, h.v, "HIST_BACKFILL", 0))
            continue
        reasons = [name for name, a, b in (("o", lv.o, h.o), ("h", lv.h, h.h), ("l", lv.l, h.l), ("c", lv.c, h.c))
                   if _pct_diff(a, b) > tolerance_pct]
        if h.v > 0 and _pct_diff(lv.v, h.v) > volume_tolerance_pct:
            reasons.append("v")
        if reasons:
            res.replace.append(Bar(h.symbol, "1m", ts, h.o, h.h, h.l, h.c, h.v, "HIST", lv.n_ticks))
            res.mismatches.append((lv, h, ",".join(reasons)))
        else:
            res.matched += 1
    return res
