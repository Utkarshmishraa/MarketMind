"""T-2194 (live Thu 29 Oct 2026: market-data /quotes p95 2.0 s, decisions' quote screen asks its stocks in batches of
50 about once a minute; /option-quotes p95 2.0 s for decisions' liquidity reads). Causes: a batch with ANY name the
stream does not hold waited for the Kite REST refresh (the limiter queue) up to the full OPTION_QUOTE_WAIT, its stream
answers included; a REST body just past the 60 s serve window counted as nothing held, so a once-a-minute reader
waited every time; a name Kite answers nothing for was never remembered, so every read re-asked and waited; and an
option-quote read whose every miss still had its last quote waited for the running fetch anyway. Now a reader is
answered at once with what exists (stream, held, or an expired REST body labelled "stale" with its own Kite timestamp,
"missing" for a name Kite has no quote for) while ONE background refresh runs; it waits only when it has nothing at
all. No price is ever made up. SIMULATED Kite, SIMULATED engine ticks, fixed clocks, no network, no orders."""
import asyncio
import time

import pytest

from insight_data import chain as chain_mod
from insight_data.domain.chain_view import FEED_REST, FEED_WS

try:
    from .test_t1148_stream_quotes import INFY, Kite, packet, setup, view
    from .test_option_quote import SlowKite, _now
except ImportError:                                                     # pragma: no cover
    from test_t1148_stream_quotes import INFY, Kite, packet, setup, view
    from test_option_quote import SlowKite, _now

pytestmark = pytest.mark.timing   # asserts wall-clock time: the release gate runs it in the serial phase


def test_stream_answered_names_are_not_held_behind_a_rest_miss(monkeypatch):
    """Old code: the batch waited for the slow Kite refresh of ODDLOT (default wait 2.0 s) before answering INFY."""
    kite = Kite(delay=1.5)
    data, _, _ = setup(monkeypatch, view({INFY: packet(0.5)}), kite)

    async def run():
        t = time.perf_counter()
        out = await data.quotes(["NSE:INFY", "NSE:ODDLOT"])          # default wait (OPTION_QUOTE_WAIT)
        took = time.perf_counter() - t
        await asyncio.sleep(1.6)                                       # the background refresh lands
        return out, took

    out, took = asyncio.run(run())
    assert took < 0.5, took
    assert out["feeds"] == {"NSE:INFY": FEED_WS} and out["pending"] == ["NSE:ODDLOT"]
    assert kite.calls == [["NSE:ODDLOT"]]                              # fetched once, in the background
    assert data._rest_bodies["NSE:ODDLOT"][1]["last_price"] == 51.0


def test_an_expired_rest_body_is_answered_labelled_stale_while_it_is_refreshed(monkeypatch):
    """Old code: a body 90 s old (past the 60 s window) was nothing held: the once-a-minute reader waited for Kite."""
    kite = Kite(delay=1.5)
    data, _, _ = setup(monkeypatch, None, kite)
    body = {"last_price": 48.0, "timestamp": "2026-10-26 10:58:30", "ohlc": {"close": 47.0}}
    data._rest_bodies["NSE:ODDLOT"] = (time.monotonic() - 90.0, body)

    async def run():
        t = time.perf_counter()
        out = await data.quotes(["NSE:ODDLOT"])
        took = time.perf_counter() - t
        await asyncio.sleep(1.6)
        return out, took

    out, took = asyncio.run(run())
    q = out["quotes"]["NSE:ODDLOT"]
    assert took < 0.5, took
    assert q["stale"] is True and q["feed"] == FEED_REST and q["cache_age_seconds"] >= 90.0
    assert q["last_price"] == 48.0 and q["timestamp"] == "2026-10-26 10:58:30"   # Kite's own values, never made up
    assert out["pending"] == [] and kite.calls == [["NSE:ODDLOT"]]              # the refresh ran behind it


def test_a_body_older_than_the_stale_bound_is_never_served(monkeypatch):
    data, _, _ = setup(monkeypatch, None, Kite(delay=5.0))
    data._rest_bodies["NSE:ODDLOT"] = (time.monotonic() - chain_mod.REST_SERVE_STALE_MAX - 1.0, {"last_price": 1.0})
    out = asyncio.run(data.quotes(["NSE:ODDLOT"], wait=0.05))
    assert out["quotes"] == {} and out["pending"] == ["NSE:ODDLOT"]


def test_a_name_kite_has_no_quote_for_is_missing_not_waited_for_again(monkeypatch):
    """Old code: never remembered, so every read asked Kite again and waited for the answer."""
    class NoOdd(Kite):
        async def quote(self, names):
            got = await super().quote(names)
            return {n: v for n, v in got.items() if n != "NSE:ODDLOT"}
    kite = NoOdd(delay=0.3)
    data, _, _ = setup(monkeypatch, None, kite)

    async def run():
        first = await data.quotes(["NSE:ODDLOT"])                     # nothing held: waits for the one fetch
        t = time.perf_counter()
        second = await data.quotes(["NSE:ODDLOT"])
        return first, second, time.perf_counter() - t

    first, second, took = asyncio.run(run())
    assert first["missing"] == ["NSE:ODDLOT"] and first["pending"] == []
    assert second["missing"] == ["NSE:ODDLOT"] and second["quotes"] == {} and took < 0.1, took
    assert kite.calls == [["NSE:ODDLOT"]]                              # not re-asked within OPTION_QUOTE_TTL


def test_an_option_read_with_recent_quotes_does_not_wait_for_the_running_fetch(monkeypatch):
    """Old code: a read whose miss still had its last quote (inside the 60 s window) waited for the fetch another
    reader had started, up to the full OPTION_QUOTE_WAIT."""
    _now(monkeypatch)
    kite = SlowKite()
    data = chain_mod.InsightData(kite, ttl=3.0)

    async def run():
        first = asyncio.create_task(data.option_quotes(["STOCK126OCT100PE"], wait=1.0))
        await asyncio.sleep(0)
        await asyncio.sleep(0)
        kite.release.set()
        await first
        key = "optquote:STOCK126OCT100PE"
        at, body = data._cache[key]
        data._cache[key] = (at - 15.0, body)                          # past the 10 s TTL, inside the serve window
        kite.release = asyncio.Event()                                # the refetch is held (limiter queue)
        other = asyncio.create_task(data.option_quotes(["STOCK226OCT100PE"], wait=1.0))   # starts the fetch
        await asyncio.sleep(0)
        await asyncio.sleep(0)
        t = time.perf_counter()
        again = await data.option_quotes(["STOCK126OCT100PE"])        # default wait (OPTION_QUOTE_WAIT)
        took = time.perf_counter() - t
        kite.release.set()
        await other
        return again, took, body

    again, took, body = asyncio.run(run())
    assert took < 0.5, took
    assert again["pending"] == [] and again["quotes"]["STOCK126OCT100PE"]["timestamp"] == body["timestamp"]
