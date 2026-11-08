"""T-3051: today's bars of a chart from the live stream the collector already holds, instead of a Kite call per read.

Live 6 Nov (server-chart p50 925 ms in quiet windows, 0.4-1.5 s waits): the forming bar is never held by market-data, so
every chart read with a miss asked Kite for today's tail, and a page's 3-7 chart reads burst at the shared 2.5/s history
budget. The collector holds the same contract's closed minutes on its one Kite WebSocket (GET /bars/{token}, the path
ideas reads through ideas.bar_source, T-1176; ``leased=true`` also answers for a leased option contract).

A stream answer replaces the Kite read only when it PROVES the part it replaces: in session, gap-free from that bar on
(``covers_from``, null while a gap is open) and current (``complete_through`` at most one minute + ENGINE_MAX_LAG behind
the read's end). Anything else (not on the stream, down, malformed, behind, an unverified day) goes on to Kite through
market-data as before, bounded by that read's own budget. Gap-free but not current or not in session (a stock's series
ends at its own close, before the F&O close; the market closed and Kite's final read is out) it only stands in for today's
bars while that Kite read has not answered: the display cache does not hold them.

Bars equal a Kite read's: the session-open grid of market-data (shared.contracts.kite_history.last_bar_open), built only
from minutes that traded, and the row shape of chart_history_service.parse_rows. A bucket that has not ended is shown from
its closed minutes (a Kite read also returns the forming bar; the live ticks draw the minute still open). An index has
no traded volume in Kite's candles, while the engine's index bars carry the future's: 0 here, as a Kite read gives.
An equity's or contract's in-session volume is the tick delta (collector/bars.py); these rows are never stored, so Kite's
own values replace them once the market is closed.

SIGNAL_ENGINE_URL unset (unit tests, a machine without a collector): no stream read at all. No Kite call here, no sleep.
"""
from __future__ import annotations

import asyncio
import bisect
import logging
import os
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta

import httpx

import shared.session
from shared.contracts.engine_bars import (CLOCK, ENGINE_MAX_LAG, SESSION_GRID, MinuteRow, ONE_MINUTE, closed_days_end,
                                          parse_bars_body, resample)
from shared.contracts.kite_history import bar_step, last_bar_open

_log = logging.getLogger(__name__)

IST = shared.session.IST
ENGINE_URL_ENV = "SIGNAL_ENGINE_URL"
READ_TIMEOUT_S = 0.25            # a technical bound: the chart's own tail wait (chart_history_service.TAIL_WAIT_SECONDS)
MEMO_S = 1.0                     # a page's reads of one contract share one collector read; a closed minute moves once a minute
MEMO_TOKENS = 256                # technical bound of the memo
UNKNOWN_TOKEN_BACKOFF_S = 60.0   # not on the stream: not asked again for this long (a lease starts within a pass)
DOWN_BACKOFF_S = (5.0, 20.0, 80.0, 300.0)   # by failures in a row, as ideas.bar_source (T-3024). A load control, UNCALIBRATED


class StreamReader:
    """Reads the collector's closed minutes of one contract, with one read in flight per contract and a back-off."""

    def __init__(self, base: str | None = None, client=None, clock: Callable[[], float] = time.monotonic) -> None:
        self._base, self._client, self._clock = base, client, clock
        self._memo: dict[int, tuple[datetime, float, asyncio.Future]] = {}
        self._unknown: dict[int, float] = {}
        self._down_until = 0.0
        self._failures = 0
        self.counters = {"reads": 0, "unknown": 0, "failed": 0, "retried": 0}

    def base(self) -> str:
        return (self._base if self._base is not None else os.getenv(ENGINE_URL_ENV) or "").rstrip("/")

    def enabled(self) -> bool:
        return bool(self.base())

    def _failed(self, why: str) -> None:
        if self._clock() < self._down_until:
            return    # reads in flight when the first one failed are the same incident
        wait = DOWN_BACKOFF_S[min(self._failures, len(DOWN_BACKOFF_S) - 1)]
        self._failures += 1
        self._down_until = self._clock() + wait
        self.counters["failed"] += 1
        _log.info("chart_stream_unavailable reason=%s retry_s=%.0f", why, wait)

    async def _get(self, token: int, since: datetime):
        if self._client is None:
            self._client = httpx.AsyncClient(timeout=READ_TIMEOUT_S)
        url, params = f"{self.base()}/bars/{int(token)}", {"since": since.isoformat(), "leased": "true"}
        try:
            return await self._client.get(url, params=params, timeout=READ_TIMEOUT_S)
        except httpx.RemoteProtocolError:   # a reused keep-alive connection the peer just closed: a read, asked once more
            self.counters["retried"] += 1
            return await self._client.get(url, params=params, timeout=READ_TIMEOUT_S)

    async def _read(self, token: int, since: datetime) -> tuple[list[MinuteRow], datetime | None, datetime] | None:
        self.counters["reads"] += 1
        try:
            response = await self._get(token, since)
        except (httpx.HTTPError, OSError, asyncio.TimeoutError) as exc:
            self._failed(type(exc).__name__)
            return None
        status = getattr(response, "status_code", 0)
        try:
            body = response.json()
        except ValueError:
            body = None
        if status == 404 and isinstance(body, dict) and body.get("error") == "UNKNOWN_TOKEN":
            self._failures = 0
            self.counters["unknown"] += 1
            self._unknown[token] = self._clock() + UNKNOWN_TOKEN_BACKOFF_S
            return None
        parsed = parse_bars_body(body) if status == 200 else None
        if parsed is None:
            self._failed(f"HTTP {status}" if status != 200 else "malformed")
            return None
        self._failures = 0
        return parsed

    async def minutes(self, token: int, since: datetime) -> tuple[list[MinuteRow], datetime | None, datetime] | None:
        """(closed minutes from ``since``, covers_from, complete_through), or None when the stream cannot answer."""
        now = self._clock()
        if now < self._down_until or self._unknown.get(token, 0.0) > now:
            return None
        held = self._memo.get(token)
        if held is None or held[0] != since or now - held[1] >= MEMO_S:
            if len(self._memo) >= MEMO_TOKENS:
                self._memo = {k: v for k, v in self._memo.items() if not v[2].done()}
            held = (since, now, asyncio.ensure_future(self._read(token, since)))
            self._memo[token] = held
        return await asyncio.shield(held[2])


DEFAULT_READER = StreamReader()


def chart_rows(minutes: list[MinuteRow], interval: str, *, index: bool) -> list[dict]:
    """Closed minutes -> the chart's rows of ``interval`` on market-data's grid (the shape of parse_rows)."""
    rows = []
    step = int(bar_step(interval).total_seconds() // 60)    # market-data's grid: the session's, day bars at midnight
    for b in resample(sorted(minutes, key=lambda m: m.open_time), step, CLOCK if interval == "day" else SESSION_GRID):
        at = b.at.astimezone(IST)
        rows.append({"time": int(at.timestamp()), "date": at.isoformat(), "open": b.open, "high": b.high, "low": b.low,
                     "close": b.close, "volume": 0 if index else b.volume})
    return rows


@dataclass(frozen=True)
class StreamTail:
    """What the stream proved for one read."""
    rows: list[dict]        # the chart's rows from ``from_ts`` on
    from_ts: int            # the first bar the stream answers for (epoch s)
    closed_end: datetime    # the end of the closed sessions (shared.contracts.engine_bars.closed_days_end)
    whole: bool             # in session and current: the stream replaces the Kite tail; otherwise it only stands in

    def over(self, rows: list[dict]) -> list[dict]:
        """``rows`` (oldest first) with everything from ``from_ts`` on replaced by the stream's."""
        return rows[:bisect.bisect_left(rows, self.from_ts, key=lambda c: c["time"])] + self.rows


async def read_stream_tail(reader: StreamReader, token: int, interval: str, tail_start: datetime, to_dt: datetime,
                           now: datetime, *, index: bool) -> StreamTail | None:
    """The stream's answer for today's part of a chart's tail read ([tail_start, to_dt]), or None when it cannot prove it.
    Time of day: shared.session only. ``tail_start`` is where the cache stops being known (its newest bar, which may have
    been forming, or a gap in today's bars); before today the closed sessions are not the stream's."""
    local = now.astimezone(IST)
    day = local.date()
    if to_dt.astimezone(IST).date() != day or shared.session.session_open_at(day, "CM_CAS") is None:
        return None
    opened = local.replace(hour=(grid := shared.session.grid_open(day)).hour, minute=grid.minute, second=0, microsecond=0)
    if local < opened + ONE_MINUTE:
        return None     # no closed bar can exist yet (before the open: stored bars, T-3033)
    closed_end = closed_days_end(day)
    if closed_end is None:
        return None
    quiet = shared.session.quiet_since(local)
    end = min(to_dt, quiet) if quiet is not None else to_dt
    proven = max(opened, last_bar_open(interval, tail_start).replace(tzinfo=IST))
    answer = await reader.minutes(token, opened)
    if answer is None:
        return None
    minutes, covers, through = answer
    if covers is None or covers > proven:
        return None
    current = through >= end - timedelta(minutes=1) - ENGINE_MAX_LAG
    from_ts = int(proven.timestamp())
    return StreamTail([r for r in chart_rows(minutes, interval, index=index) if r["time"] >= from_ts], from_ts,
                      closed_end, quiet is None and current)
