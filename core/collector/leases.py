"""Stage 3 (T-1552 / T-1553): 1-minute bars of the option contracts decisions lease into the stream.

docs/architecture/market-data-owner.md section 2. A lease (``POST /leases``, collector.lease_bars) puts a contract on the
engine's ONE Kite WebSocket; its ticks are spooled (the day's tick tape, compacted per symbol at the close exactly like
the universe's) and fed here, to the engine's normal 1m builder (``bars.BarBuilder``, FO session). No second builder.

One ``ContractRuntime`` per leased contract quacks like a ``SymbolRuntime`` for ``bars_read`` (``GET /bars/{token}
?leased=1``, the contract of ``ideas/bar_source.py``):

* until the subscription's first tick, the series is gap-open (``covers_from`` null): nothing is served;
* ``stream_from`` = the minute after the minute the first tick was RECEIVED: every bar opening before it may be partial
  (the subscription started inside it) and is never kept from the stream; ``[-inf, stream_from)`` is a hole;
* the back-fill (once per lease, ``leases.backfill``) asks market-data for ``[open of the first back-filled session,
  stream_from)`` after that minute closed (market-data's day cache: completed days and today's held minutes cost no Kite
  call). Success heals the hole, so ``covers_from`` = the first back-filled bar; failure keeps it (fail closed: a
  window reaching before ``stream_from`` falls through to history);
* a WebSocket gap or a queue overflow marks a hole over its minutes (service._on_gap), so ``covers_from`` moves on.

Decision support only: read-only market data, no order API, no Kite call here (the back-fill goes through market-data).
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Dict, List, Optional

import shared.session

from .bars import ONE_MIN, BarBuilder, current_schedule, in_session, minute_floor, session_window, to_ist
from .types import Bar, Tick

UTC = timezone.utc
FO = "FO"                                   # config/session_schedule.yaml segment of equity derivatives
STREAM_STOCK_SEGMENT = "CM_NONCAS"          # same file: equity cash, stocks without derivatives (T-3050)
STREAM_INDEX_SEGMENT = "INDEX"              # same file: published index values (T-3709)
EPOCH = datetime(1970, 1, 1, tzinfo=UTC)
BARS_PER_SESSION = 375                     # 09:15-15:30 continuous F&O session
BACKFILL_SETTLE_S = 5.0                    # after the close grace: the minute before stream_from is final at Kite
# T-2892: a failed back-fill (market-data down, Kite error) is tried again this long later, at most BACKFILL_ATTEMPTS
# times in all, so a lease's hole heals once the source is back and a broken source costs at most that many calls per
# lease. A load control inside the recorder's Kite share, no trading value; UNCALIBRATED.
BACKFILL_RETRY_S = 60.0
BACKFILL_ATTEMPTS = 3


class _MinuteSeries:
    """Closed 1m bars by open time (bounded). ``series("1m")`` is what bars_read serves."""

    def __init__(self, keep: int):
        self.keep = keep
        self._bars: Dict[datetime, Bar] = {}

    def put(self, bar: Bar) -> None:
        self._bars[to_ist(bar.ts_open)] = bar
        if len(self._bars) > self.keep:
            for ts in sorted(self._bars)[: len(self._bars) - self.keep]:
                del self._bars[ts]

    def has(self, ts: datetime) -> bool:
        return to_ist(ts) in self._bars

    def series(self, tf: str) -> List[Bar]:
        if tf != "1m":
            return []
        return [self._bars[k] for k in sorted(self._bars)]


class ContractRuntime:
    """One leased option contract. Attributes named as ``service.SymbolRuntime`` where bars_read reads them."""
    kind = "CONTRACT"
    has_fut = False

    def __init__(self, token: int, symbol: str, tier: str, leased_epoch: float, grace_s: float, sessions: int,
                 backfill: bool, segment: str = FO):
        self.token, self.symbol, self.tier = int(token), symbol, tier
        self.segment = segment
        self.builder = BarBuilder(symbol, grace_s, segment=segment)
        self.pending_idx: dict = {}
        self.stack = _MinuteSeries(BARS_PER_SESSION * (max(1, sessions) + 1))
        self.sessions = max(1, int(sessions))
        self.warm = True
        self.gap_pending = True                 # until the subscription's first tick
        self.bar_holes: list = []
        self.leased_epoch = leased_epoch
        self.first_tick_epoch: Optional[float] = None
        self.stream_from: Optional[datetime] = None
        self.known_from: Optional[datetime] = None   # the series is complete from this minute (bars_read.covers_from)
        self.backfill = "waiting" if backfill else "off"   # waiting | done | failed | not_needed | off
        self.backfill_bars = 0
        self.backfill_attempts = 0
        self.backfill_retry_at: Optional[datetime] = None
        self.partial_dropped = 0
        self.ticks = 0
        self.last_tick = None

    # -- the stream ---------------------------------------------------------------------------------------------
    def on_tick(self, t: Tick) -> List[Bar]:
        """Feed one tick; returns the 1m bars it closed that the series kept."""
        self.ticks += 1
        if t.ltp and t.ltp > 0:
            self.last_tick = (float(t.ltp), t.ts_exchange or t.ts_recv)
        if self.first_tick_epoch is None:
            self.first_tick_epoch = t.ts_recv.timestamp()
            self.stream_from = minute_floor(to_ist(t.ts_recv)) + ONE_MIN
            self.bar_holes = [(to_ist(EPOCH), self.stream_from)]
            self.gap_pending = False
            if self.backfill == "waiting" and not self._needs_backfill():
                self.backfill = "not_needed"
                self.bar_holes = []
                self.known_from = self.stream_from      # nothing of the session before the stream: complete
        return self._keep(self.builder.on_tick(t))

    def flush(self, now: datetime) -> List[Bar]:
        return self._keep(self.builder.flush(now))

    def _keep(self, closed: List[Bar]) -> List[Bar]:
        kept = []
        for bar in closed:
            if self.stream_from is None or to_ist(bar.ts_open) < self.stream_from:
                self.partial_dropped += 1          # the subscription started inside this minute: maybe partial
                continue
            self.stack.put(bar)
            kept.append(bar)
        return kept

    # -- the back-fill ------------------------------------------------------------------------------------------
    def _needs_backfill(self) -> bool:
        """False when no session minute of its day lies before ``stream_from`` (a lease before the open)."""
        sf = self.stream_from
        if sf is None or self.sessions > 1:
            return True
        window = session_window(sf.date(), self.segment)
        if window is None:
            return True
        return sf > sf.replace(hour=window[0].hour, minute=window[0].minute)   # a session minute before the stream

    def backfill_due(self, now: datetime, grace_s: float) -> bool:
        if self.backfill == "failed":           # T-2892: retried later, a bounded number of times
            return (self.backfill_attempts < BACKFILL_ATTEMPTS and self.backfill_retry_at is not None
                    and to_ist(now) >= self.backfill_retry_at)
        return (self.backfill == "waiting" and self.stream_from is not None
                and to_ist(now) >= self.stream_from + timedelta(seconds=grace_s + BACKFILL_SETTLE_S))

    def backfill_failed(self, now: datetime) -> None:
        self.backfill = "failed"
        self.backfill_retry_at = to_ist(now) + timedelta(seconds=BACKFILL_RETRY_S)

    def backfill_window(self, first_day: date) -> tuple:
        """[start, end] for the history read: the schedule's open of ``first_day`` (Muhurat 14:20) through the last
        minute before stream_from. No era for the day: 00:00 IST (shared.session.fetch_start: a wider bound never
        invents an open; merge_backfill keeps FO-session minutes only)."""
        start = shared.session.fetch_start(first_day, self.segment, current_schedule())
        return start, self.stream_from - ONE_MIN

    def merge_backfill(self, bars: List[Bar], start: datetime) -> int:
        """History bars before ``stream_from`` (its session only); then the hole before the stream is healed."""
        n = 0
        for b in bars:
            ts = to_ist(b.ts_open)
            if start <= ts < self.stream_from and in_session(ts, self.segment):
                self.stack.put(Bar(self.symbol, "1m", ts, b.o, b.h, b.l, b.c, b.v, "HIST_BACKFILL", 0))
                n += 1
        self.bar_holes = [h for h in self.bar_holes if not (h[1] == self.stream_from and h[0] <= start)]
        self.known_from = start                 # bars_read.covers_from: complete from here (a quiet minute has no bar)
        self.backfill, self.backfill_bars = "done", n
        return n

    def view(self) -> dict:
        series = self.stack.series("1m")
        return {"token": self.token, "symbol": self.symbol, "tier": self.tier, "segment": self.segment,
                "first_tick_at": (datetime.fromtimestamp(self.first_tick_epoch, UTC).isoformat()
                                  if self.first_tick_epoch else None),
                "stream_from": self.stream_from.astimezone(UTC).isoformat() if self.stream_from else None,
                "backfill": self.backfill, "backfill_bars": self.backfill_bars, "bars": len(series),
                "ticks": self.ticks, "partial_dropped": self.partial_dropped, "holes": len(self.bar_holes)}


class StreamStockRuntime(ContractRuntime):
    """T-3050: one stream-only stock (``universe.stream_stocks``): pinned on the socket from connect, tick tape and today's
    1m bars for /bars, nothing else (no warm-up history, indicators, rules or scanner row), so an extra stock costs a few
    hundred KB where a full engine stock costs its indicator series. A first tick after the open (a late login, a restart)
    takes the same one back-fill as a lease; ideas read the closed days from market-data's stored days (T-3024)."""
    kind = "STOCK"

    def __init__(self, token: int, symbol: str, grace_s: float, epoch: float, backfill: bool):
        super().__init__(token, symbol, "A", epoch, grace_s, 1, backfill, segment=STREAM_STOCK_SEGMENT)


class StreamIndexRuntime(ContractRuntime):
    """T-3709: one index spot of ``shared.contracts.kite_names.INDEX_SPOT_NAMES`` outside the engine universe
    (``universe.stream_indices``: MIDCPNIFTY, NIFTYNXT50, SENSEX, BANKEX, NIFTYFPI, SENSEX50 ...): pinned from connect, its
    ticks stored in the tick tape and its 1m bars built on the INDEX session (config/session_schedule.yaml), like a stream
    stock: no warm-up history, rules or scanner row. An index has no traded volume (Kite sends 0), and none is borrowed
    from a future here."""
    kind = "INDEX"
    volume_source = "TRADED"     # store.TRADED_VOLUME: the index's own (zero) volume, never a future's

    def __init__(self, token: int, symbol: str, grace_s: float, epoch: float, backfill: bool):
        super().__init__(token, symbol, "A", epoch, grace_s, 1, backfill, segment=STREAM_INDEX_SEGMENT)
