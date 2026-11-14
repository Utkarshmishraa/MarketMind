"""T-3617 (from the T-568 measurement of 13 Nov 2026): the 'exit' alert latency had p90 1087 s, all of it NOT_OFFERED rows
of the options lane on the 09:45 candle ('Missed: seen 18 min after the 09:45 candle'), found in one lane pass at 10:03
IST; the same batch at 10:03 on 11 and 12 Nov.

Root cause, two parts: (1) the latency summary counted NOT_OFFERED (an information row, never an exit) as an exit;
(2) the lane's 1-minute reads (urgent, a 4 s budget, T-3465) stood in the limiter's lock queue behind the first hour's
card and sweep reads (urgent, no deadline): T-3465 made them give up in time, but every one still gave up while the line
lasted, so a trigger was first seen when the line cleared. An urgent read with a deadline now takes the next free slot
ahead of the queued line; the 2 requests/s spacing holds. Virtual event-loop clock (no real waits), fixed 13 Nov
times; no Kite."""
from __future__ import annotations

import asyncio

from ideas import clock as clk
from ideas.ideas.pacing import LimiterDeadline, RateLimiter
from ideas.inbox import latency_summary
from ideas.tests.test_ideas_latency_t267 import VirtualPasses


def test_exit_offer_not_offered_rows_are_notices_not_exits():
    rows = [{"event_type": "NOT_OFFERED", "category": "OPTION_IDEA", "symbol": "SIEMENS",
             "event_at": "2026-11-13T09:45:00+05:30", "received_at": "2026-11-13T04:33:08+00:00"},
            {"event_type": "STOP_HIT", "category": "OPTION_IDEA", "symbol": "PNB",
             "event_at": "2026-11-13T10:15:00+05:30", "received_at": "2026-11-13T04:45:09+00:00"}]
    got = latency_summary(rows, 90)
    assert got["groups"]["exit"]["events"] == 1 and got["groups"]["exit"]["max_seconds"] == 9.0
    assert got["groups"]["notice"]["events"] == 1 and got["groups"]["notice"]["max_seconds"] == 1088.0


def test_exit_offer_lane_read_goes_ahead_of_a_long_urgent_line_and_spacing_holds(monkeypatch):
    with VirtualPasses(monkeypatch) as virtual:
        async def main():
            limiter = RateLimiter(2.0)                 # the live Kite history budget: 2 requests a second
            grants: list[float] = []

            async def card_read():                     # the first hour's card and sweep reads: urgent, no deadline
                await limiter.wait(urgent=True)
                grants.append(clk.monotonic())
            line = [asyncio.ensure_future(card_read()) for _ in range(200)]   # ~100 s of reads queued
            await asyncio.sleep(1.0)                   # the line is formed and running
            began = clk.monotonic()
            try:
                await limiter.wait(urgent=True, deadline=began + 4.0)     # the lane's 1-minute read (BARS_S 4 s)
                lane = clk.monotonic()
            except LimiterDeadline:                    # old code: queued behind the line, gave up every close
                lane = None
            grants.append(clk.monotonic() if lane is not None else float("nan"))
            await asyncio.gather(*line)
            return began, lane, grants
        began, lane, grants = virtual.run(main())
    assert lane is not None and lane - began <= 0.5 + 1e-6          # the next free slot, not after ~100 s
    ordered = sorted(grants)
    assert len(ordered) == 201 and all(b - a >= 0.5 - 1e-6 for a, b in zip(ordered, ordered[1:]))


def test_exit_offer_lane_read_still_gives_up_when_its_slot_is_past_the_deadline(monkeypatch):
    with VirtualPasses(monkeypatch) as virtual:
        async def main():
            limiter = RateLimiter(2.0)
            limiter.next_at = clk.monotonic() + 10.0   # the next free slot is 10 s away
            try:
                await limiter.wait(urgent=True, deadline=clk.monotonic() + 4.0)
            except LimiterDeadline:
                return limiter.granted, limiter.next_at
            return None
        got = virtual.run(main())
    assert got == (0, 10.0)                            # no slot taken, nothing moved
