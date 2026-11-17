"""T-2273: today's missing bars of a history read from the collector's live stream, before a Kite call.

Live 29 Oct - 12 Nov (in-app timing): GET /api/market/historical p95 0.5-1.4 s against its 500 ms budget, nearly all of
it waiting for a slot of the shared Kite history limiter. A held window is answered from the day pieces
(market_data.history_days) with no Kite call; what still went to Kite in session was today's tail: the newest bars,
never held while they are forming or settling. The collector already holds the same contract's closed minutes on its
one Kite WebSocket (GET /bars/{token}, the reader shared.stream_minutes that the server chart uses, T-3051).

The stream answers the missing part of a read only when it PROVES it, the server chart's rule: an interactive caller
(never a batch one: those want Kite's own settled values and are stored), an intraday interval, no open interest asked,
the missing range wholly inside today, in session (shared.session: a trading day, the market not quiet, at least one
minute after the open), gap-free from the first missing bar on (``covers_from``) and current (``complete_through`` at
most one minute + ENGINE_MAX_LAG behind the read's end). Anything else returns None and the read goes to Kite as before.

The bars: market-data's own session-open grid (shared.contracts.engine_bars.resample, SESSION_GRID), built from the
minutes that traded, in Kite's candle shape ``[time, open, high, low, close, volume]``. A bucket that has not ended holds
its closed minutes (a Kite read also returns the forming bar). An index has no traded volume in Kite's candles while the
collector's index bars carry the future's: 0, as Kite gives. These bars are never stored (the day pieces hold Kite's
own); the read's outcome says ``stream`` (market_data_upstream rows, /health historical_cache.stream_tails).
"""
from __future__ import annotations

import asyncio
import os
from collections.abc import Awaitable, Callable
from datetime import datetime

import shared.session
from shared.contracts.engine_bars import ENGINE_MAX_LAG, ONE_MINUTE, SESSION_GRID, resample
from shared.contracts.kite_history import bar_step, last_bar_open, naive_ist
from shared.stream_minutes import StreamReader

IST = shared.session.IST
SWITCH_ENV = "INSIGHT_HISTORY_STREAM_TAIL"     # settings registry data.history_stream_tail; default off (owner 23-24 Oct)
INDEX_SEGMENT = "INDICES"                       # Kite's instruments dump segment of an index (shared.contracts.kite_names)
TOKEN_EXCHANGES = ("NSE", "NFO", "BSE", "BFO")  # where a history token is looked up in the instrument master


class HistoryStreamTail:
    """``await tail.bars(token, interval, span_from, span_to, now)``: Kite-shaped candles of [span_from, span_to] (naive
    IST) from the stream, or None when the stream cannot prove them."""

    def __init__(self, reader: StreamReader, is_index: Callable[[int], Awaitable[bool | None]]):
        self.reader, self._is_index = reader, is_index
        self.counters = {"asked": 0, "served": 0, "not_proven": 0}

    async def bars(self, token, interval: str, span_from: datetime, span_to: datetime, now: datetime) -> list | None:
        if interval == "day" or not self.reader.enabled():
            return None
        local = now.astimezone(IST) if now.tzinfo else now.replace(tzinfo=IST)
        day = local.date()
        if span_from.date() != day or span_to.date() != day or shared.session.session_open_at(day, "CM_CAS") is None:
            return None
        if shared.session.quiet_since(local) is not None:
            return None                                 # closed: the read is cut at the last bar and held (T-3033)
        grid = shared.session.grid_open(day)
        opened = local.replace(hour=grid.hour, minute=grid.minute, second=0, microsecond=0)
        if local < opened + ONE_MINUTE:
            return None
        try:
            token = int(token)
        except (TypeError, ValueError):
            return None
        index = await self._is_index(token)
        if index is None:
            return None                                 # not in the instrument master: Kite answers (fail closed)
        self.counters["asked"] += 1
        answer = await self.reader.minutes(token, opened)
        if answer is None:
            self.counters["not_proven"] += 1
            return None
        minutes, covers, through = answer
        proven = max(opened, last_bar_open(interval, span_from).replace(tzinfo=IST))
        end = min(span_to.replace(tzinfo=IST), local)
        if covers is None or covers > proven or through < end - ONE_MINUTE - ENGINE_MAX_LAG:
            self.counters["not_proven"] += 1
            return None
        step = int(bar_step(interval).total_seconds() // 60)
        out = []
        for b in resample(sorted(minutes, key=lambda m: m.open_time), step, SESSION_GRID):
            at = b.at.astimezone(IST)
            if span_from <= naive_ist(at) <= span_to:
                # T-3864 review: a bucket that has ended is returned only once the stream has closed all of it. A stock
                # whose last minute is still open at the collector (its first tick of the next minute not processed
                # yet) reports complete_through = that minute's open; within ENGINE_MAX_LAG that counted as proven
                # and the ended 5-minute bucket came back without its last minute, as if closed. Kite answers instead.
                ends = at + bar_step(interval)
                if ends <= local and ends > through:
                    self.counters["not_proven"] += 1
                    return None
                out.append([at.strftime("%Y-%m-%dT%H:%M:%S%z"), b.open, b.high, b.low, b.close,
                            0 if index else int(b.volume)])
        self.counters["served"] += 1
        return out


def master_index_lookup(master_of: Callable[[], object]) -> Callable[[int], Awaitable[bool | None]]:
    """``await lookup(token)``: True for an index, False for any other instrument, None when the instrument master
    (market_data.instrument_master, ``master_of()``; None before the first list) does not know the token. Kept per token:
    a token's segment does not change within the process's day."""
    known: dict[int, bool] = {}

    def _find(master, token: int) -> bool | None:
        for exchange in TOKEN_EXCHANGES:
            rows = master.token_history(exchange, token)
            if rows:
                return rows[-1].get("segment") == INDEX_SEGMENT
        return None

    async def lookup(token: int) -> bool | None:
        if token in known:
            return known[token]
        master = master_of()
        if master is None:
            return None
        found = await asyncio.to_thread(_find, master, token)
        if found is not None:
            known[token] = found
        return found

    return lookup


def from_environment(master_of: Callable[[], object], environ=None) -> HistoryStreamTail | None:
    """The service's stream tail, or None (every history read asks Kite, as before). On only when the switch
    ``INSIGHT_HISTORY_STREAM_TAIL`` is true (default off: a new market-data read path ships switched off until proven
    live, owner 23-24 Oct 2026) and SIGNAL_ENGINE_URL names an acceptable collector (market_data.chain.engine_base)."""
    from market_data.chain import ENGINE_URL_ENV, engine_base
    env = os.environ if environ is None else environ
    if str(env.get(SWITCH_ENV, "")).strip().lower() not in ("1", "true", "yes", "on") or not env.get(ENGINE_URL_ENV):
        return None
    collector_url = engine_base()
    if collector_url is None:
        return None
    return HistoryStreamTail(StreamReader(base=collector_url), master_index_lookup(master_of))
