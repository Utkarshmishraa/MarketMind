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

import bisect
from dataclasses import dataclass
from datetime import datetime, timedelta

import shared.session
from shared.contracts.engine_bars import (CLOCK, ENGINE_MAX_LAG, SESSION_GRID, MinuteRow, ONE_MINUTE, closed_days_end,
                                          resample)
from shared.contracts.kite_history import bar_step, last_bar_open
# T-2273: the one collector bar reader, shared with market-data's history read (its back-offs and memo live there)
from shared.stream_minutes import StreamReader

IST = shared.session.IST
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
    # T-4224 (live 19 Nov 2026, 16:13: the BANKEX chart said "Last 70,255.83 +0.50 %" while the ticker and the Option chain
    # said 71,035.37 +1.80 %: the stream's series of that index ended at the 11:14 minute): after the close the stream
    # stands in for Kite's queued final read only when it REACHES the close; a series that stops earlier is not the day's
    # close, and its last bar must never be shown as the last price of a closed market.
    if quiet is not None:
        # the cash market's last minute (a stock's and an index's series end at the cash close, before the F&O close that
        # began the quiet spell): the series must reach it. No cash window known: the F&O close as before.
        cash_close = shared.session.load().at(day, shared.session.load().close_time(day, "CM_NONCAS"))
        if through < (cash_close or end) - ENGINE_MAX_LAG:
            return None
    from_ts = int(proven.timestamp())
    return StreamTail([r for r in chart_rows(minutes, interval, index=index) if r["time"] >= from_ts], from_ts,
                      closed_end, quiet is None and current)
