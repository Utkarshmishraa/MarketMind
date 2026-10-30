"""Perf sweep 30 Oct (T-2213 risk-budget, T-2316 / T-2022 risk-day: 0.5-1.1 s in the session while each answers alone
in 30-40 ms; the same budget feeds the Desk watch, card sizing, the premarket plan and the personal summary).

Root cause: every read asked the server for the Kite margins and the Tracker for the personal positions on the request
path (a 2 s positions memo, no margins memo), so each read waited for both round trips, and for Kite itself whenever the
server's own 10 s margins cache had expired. Now each source has one kept answer (read_flights.KeptAnswers): a read
inside the serve-stale window never waits on the upstream read; one background read replaces the answer. A failed read
is never kept (unknown stays unknown, with its reason).

Fixed monotonic clock; the upstream reads are stand-ins held on Events (no sleeps, no network); SIMULATED values."""
from __future__ import annotations

import asyncio

from orchestrator import risk_budget_router as rbr
from orchestrator.ideas import monitor

CFG = {"equity": {"source_url": "http://127.0.0.1:8000/broker/kite/margins"}}
TRACKER = "http://127.0.0.1:8002"


def _clock(monkeypatch) -> dict:
    now = {"t": 5000.0}
    monkeypatch.setattr(rbr.clk, "monotonic", lambda: now["t"])
    return now


def test_a_margins_read_inside_the_stale_window_never_waits_on_the_server(monkeypatch):
    now = _clock(monkeypatch)
    calls, gate = [], {"event": None}

    async def margins(cfg):
        calls.append(len(calls) + 1)
        if gate["event"] is not None:
            await gate["event"].wait()
        return {"live_balance": 1000.0 * len(calls), "fetched_at": f"read-{len(calls)}"}, None
    monkeypatch.setattr(rbr, "fetch_margins", margins)

    async def main():
        assert (await rbr.kept_margins(CFG))[0]["fetched_at"] == "read-1"
        assert (await rbr.kept_margins(CFG))[0]["fetched_at"] == "read-1" and calls == [1]   # inside the keep window
        now["t"] += rbr.MARGINS_KEEP_S + 1
        gate["event"] = asyncio.Event()                 # the server does not answer until released
        served, reason = await asyncio.wait_for(rbr.kept_margins(CFG), 1.0)   # old code: waited for the server
        assert served["fetched_at"] == "read-1" and reason is None          # its own fetched_at says its age
        for _ in range(5):
            await asyncio.sleep(0)                      # let the background read start (scheduling only)
        assert calls == [1, 2] and len(rbr.KEPT_MARGINS.rebuilding) == 1    # one background read
        gate["event"].set()
        await asyncio.gather(*rbr.KEPT_MARGINS.rebuilding.values())
        gate["event"] = None
        assert (await rbr.kept_margins(CFG))[0]["fetched_at"] == "read-2"
        now["t"] += rbr.MARGINS_SERVE_STALE_S + 1       # too old to serve: the read waits for a fresh answer
        assert (await rbr.kept_margins(CFG))[0]["fetched_at"] == "read-3"
    asyncio.run(main())


def test_an_unavailable_upstream_is_never_kept(monkeypatch):
    _clock(monkeypatch)
    answers = [(None, "Kite margins unavailable: SIMULATED"), ({"live_balance": 5.0}, None)]

    async def margins(cfg):
        return answers.pop(0)
    monkeypatch.setattr(rbr, "fetch_margins", margins)

    async def main():
        assert await rbr.kept_margins(CFG) == (None, "Kite margins unavailable: SIMULATED")
        assert (await rbr.kept_margins(CFG))[0] == {"live_balance": 5.0}      # the next read asks again
    asyncio.run(main())


def test_positions_are_the_monitors_shared_tracker_read_kept_between_reads(monkeypatch):
    now = _clock(monkeypatch)
    reads, gate = [], {"event": None}

    async def tracker_positions(url, timeout):
        reads.append(monitor._SHARED_TRACKER_READ.get())   # joins the Desk's identical read in flight (T-2263)
        if gate["event"] is not None:
            await gate["event"].wait()
        return {"items": [], "read": len(reads)}, None
    monkeypatch.setattr(monitor, "tracker_positions", tracker_positions)

    async def main():
        assert (await rbr.fetch_positions(TRACKER))[0]["read"] == 1
        now["t"] += rbr.POSITIONS_KEEP_S + 1
        gate["event"] = asyncio.Event()
        body, reason = await asyncio.wait_for(rbr.fetch_positions(TRACKER), 1.0)   # old code: a Tracker round trip
        assert body["read"] == 1 and reason is None
        gate["event"].set()
        await asyncio.gather(*rbr.KEPT_POSITIONS.rebuilding.values())
        assert (await rbr.fetch_positions(TRACKER))[0]["read"] == 2
        assert reads == [True, True]
        assert await rbr.fetch_positions(None) == (None, "Trade Tracker not configured")
    asyncio.run(main())
