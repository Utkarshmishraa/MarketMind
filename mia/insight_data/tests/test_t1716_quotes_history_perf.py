"""T-1716: market-data's own /quotes and history routes, the slow layer under the Dashboard.

Live (operational telemetry, 22-24 Oct): /api/market/quotes p50 2.5-3.7 s in session, 1.0-2.0 s off-market (many reads
ended at the 2.0 s OPTION_QUOTE_WAIT with names still pending); /api/market/historical p50 ~0.4 s on Saturday for the
server's chart tail reads. Root causes, each pinned below:
1. Off-market the engine stream holds no packet from today, so every /quotes name goes to Kite REST; a held REST body
   older than 60 s counted as nothing held, so each read past a minute waited for a Kite call (limiter slot + RTT) of a
   price that cannot change until the next pre-open.
2. Every Kite quote reader (index list, both chains, option quotes, /quotes) took the quote lock and made its OWN call:
   N concurrent readers paid N limiter slots one after another.
3. A chart tail read (``to`` = now) on a closed market asked Kite for the empty minutes since the last read, on every
   read.
SIMULATED Kite only (fakes and httpx MockTransport), fixed clocks, no network, no sleeps for timing, no orders."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta
from types import SimpleNamespace

import httpx
import pytest

from insight_data import chain as chain_mod
from insight_data import history_days as hd
from insight_data import kite as kite_mod
from insight_data.chain import InsightData
from insight_data.domain.chain_view import FEED_REST
from insight_data.kite import KiteClient, KiteError
from insight_data.options import IST

FRI_LIVE = datetime(2026, 10, 23, 14, 0, 30, tzinfo=IST)   # Friday, F&O session open
FRI_AFTER = datetime(2026, 10, 23, 16, 0, 5, tzinfo=IST)   # Friday after the 15:40 F&O close
SAT = datetime(2026, 10, 24, 13, 17, 5, tzinfo=IST)        # weekend (the live probe's hour)
MON_EARLY = datetime(2026, 10, 26, 8, 0, 5, tzinfo=IST)    # trading day, before the pre-open
MON_LIVE = datetime(2026, 10, 26, 11, 0, 30, tzinfo=IST)   # trading day, in session


# ── 1. /quotes off-market: the last good REST body answers at once ───────────────────────────────────────────────
class Clock:
    def __init__(self, now: datetime):
        self.now, self.t = now, 1000.0


class SlowKite:
    """SIMULATED Kite: the NSE dump and a REST /quote that counts calls; ``block`` makes later calls hang (Kite slow or
    the shared quote budget full)."""
    last_error = None

    def __init__(self):
        self.calls: list[list[str]] = []
        self.block = False

    async def instruments(self, exchange="NSE"):
        return [{"instrument_token": "408065", "tradingsymbol": "INFY", "segment": "NSE"}]

    async def quote(self, names):
        self.calls.append(list(names))
        if self.block:
            await asyncio.Event().wait()
        return {n: {"last_price": 1500.0, "timestamp": "2026-10-23 15:29:59", "ohlc": {"close": 1490.0}} for n in names}


@pytest.fixture
def clock(monkeypatch):
    c = Clock(SAT)
    monkeypatch.setattr(chain_mod, "datetime", type("D", (datetime,), {"now": staticmethod(lambda tz=None: c.now)}))
    monkeypatch.setattr(chain_mod, "time", SimpleNamespace(monotonic=lambda: c.t))
    return c


def _read_later(clock, built_at: datetime, read_at: datetime, seconds: float):
    kite = SlowKite()
    data = InsightData(kite, ttl=3.0)
    data.engine_ticks = None                      # no stream answer (off-market: no packet from today)

    async def run():
        clock.now = built_at
        first = await data.quotes(["NSE:INFY"])
        kite.block = True
        clock.now, clock.t = read_at, clock.t + seconds
        try:
            return first, await asyncio.wait_for(data.quotes(["NSE:INFY"], wait=60.0), timeout=0.5), kite
        except asyncio.TimeoutError:
            return first, None, kite

    return asyncio.run(run())


def test_off_market_a_body_fetched_after_the_close_is_answered_at_once_whatever_its_age(clock):
    """Old code: 30 min later the body was 'nothing held', so the reader waited for Kite (here: forever)."""
    first, later, kite = _read_later(clock, SAT, SAT + timedelta(minutes=30), 1800.0)
    assert first["feeds"] == {"NSE:INFY": FEED_REST}
    assert later is not None, "the reader waited for Kite off-market"
    body = later["quotes"]["NSE:INFY"]
    assert later["pending"] == [] and body["last_price"] == 1500.0 and body["feed"] == FEED_REST
    assert body["timestamp"] == "2026-10-23 15:29:59"     # Kite's own time: readers still judge it as old
    assert body["cache_age_seconds"] == 1800.0            # and how old this read is
    assert len(kite.calls) == 1                           # T-1748: fetched after the bars were final: no refresh


def test_monday_before_the_pre_open_still_serves_the_weekend_body(clock):
    _first, later, _kite = _read_later(clock, SAT, MON_EARLY, 2 * 86400.0)
    assert later is not None and later["quotes"]["NSE:INFY"]["feed"] == FEED_REST


@pytest.mark.parametrize("built_at, read_at", [(FRI_LIVE, FRI_LIVE + timedelta(minutes=5)),   # in session
                                               (FRI_LIVE, SAT),                                # fetched before the close
                                               (SAT, MON_LIVE)])                               # the market moved since
def test_a_body_from_a_moving_market_or_a_read_in_one_keeps_the_60_s_window(clock, built_at, read_at):
    _first, later, _kite = _read_later(clock, built_at, read_at, 300.0)
    assert later is None                                  # nothing usable held: the reader waits (bounded), as before


# ── 2. kite.quote: concurrent readers share batches ─────────────────────────────────────────────────────────────
@pytest.fixture
def mock_kite(tmp_path, monkeypatch):
    monkeypatch.setattr(kite_mod, "read_session_credentials", lambda: ("SIMULATED-key", "SIMULATED-token"))

    async def no_wait(_family):
        return None
    monkeypatch.setattr("kite_limiter.acquire", no_wait)
    state = {"calls": [], "gates": [], "fail": False}

    async def handler(request):
        symbols = request.url.params.get_list("i")
        state["calls"].append(symbols)
        gate = asyncio.Event()
        state["gates"].append(gate)
        await gate.wait()
        if state["fail"]:
            return httpx.Response(500, json={"status": "error"})
        return httpx.Response(200, json={"status": "success", "data": {s: {"last_price": 100.0} for s in symbols}})

    client = KiteClient(tmp_path, client=httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    return client, state


async def bounded(coro, seconds: float = 5.0):
    """A test that would wait forever on the old code fails instead (the old lock made one call per reader)."""
    return await asyncio.wait_for(coro, seconds)


async def _until(condition, steps: int = 500):
    for _ in range(steps):
        if condition():
            return
        await asyncio.sleep(0)
    raise AssertionError("condition not reached")


def test_readers_arriving_while_a_quote_call_runs_share_one_next_call(mock_kite):
    """Old code: four readers = four Kite calls, one after another behind the lock ([A], [B], [C, D], [A, D])."""
    kite, state = mock_kite

    async def run():
        first = asyncio.ensure_future(kite.quote(["NSE:A"]))
        await _until(lambda: len(state["calls"]) == 1)
        others = [asyncio.ensure_future(kite.quote(names))
                  for names in (["NSE:B"], ["NSE:C", "NSE:D"], ["NSE:A", "NSE:D"])]
        await _until(lambda: kite.quote_batches["reads"] == 4)
        state["gates"][0].set()
        await _until(lambda: len(state["calls"]) == 2)
        state["gates"][1].set()
        return await first, await asyncio.gather(*others)

    first, (b, cd, ad) = asyncio.run(bounded(run()))
    assert state["calls"] == [["NSE:A"], ["NSE:B", "NSE:C", "NSE:D"]]   # A joined the running call, D the next
    assert set(first) == {"NSE:A"} and set(b) == {"NSE:B"} and set(cd) == {"NSE:C", "NSE:D"}
    assert set(ad) == {"NSE:A", "NSE:D"}
    assert kite.quote_batches == {"reads": 4, "batches": 2, "kite_calls": 2, "joined": 2}


def test_a_reader_that_goes_away_does_not_cancel_the_batch_others_wait_for(mock_kite):
    kite, state = mock_kite

    async def run():
        leaving = asyncio.ensure_future(kite.quote(["NSE:A"]))
        staying = asyncio.ensure_future(kite.quote(["NSE:A", "NSE:B"]))
        await _until(lambda: len(state["calls"]) == 1)
        leaving.cancel()
        state["gates"][0].set()
        return await staying

    assert set(asyncio.run(bounded(run()))) == {"NSE:A", "NSE:B"}
    assert state["calls"] == [["NSE:A", "NSE:B"]]


def test_t1734_a_running_batch_is_held_by_a_strong_reference_and_released_when_done(mock_kite):
    """T-1734 (review nit): the batch runner was started with a bare ensure_future and no reference kept; the event loop
    holds tasks weakly, so a collected runner would leave every reader of its batch waiting. It is now held (like
    chain._refresh_tasks) until it ends."""
    import gc
    kite, state = mock_kite

    async def run():
        reader = asyncio.ensure_future(kite.quote(["NSE:A"]))
        await _until(lambda: len(state["calls"]) == 1)
        gc.collect()
        held = [t for t in kite._quote_runners if not t.done()]
        state["gates"][0].set()
        answer = await reader
        await _until(lambda: not kite._quote_runners)
        return held, answer

    held, answer = asyncio.run(bounded(run()))
    assert len(held) == 1, "the running batch runner is referenced while its Kite call is in flight"
    assert answer == {"NSE:A": {"last_price": 100.0}}


def test_a_failed_batch_raises_to_each_reader_and_is_not_stored(mock_kite):
    kite, state = mock_kite
    state["fail"] = True

    async def run():
        readers = [asyncio.ensure_future(kite.quote(["NSE:A"])), asyncio.ensure_future(kite.quote(["NSE:B"]))]
        await _until(lambda: len(state["calls"]) == 1)
        state["gates"][0].set()
        results = await asyncio.gather(*readers, return_exceptions=True)
        state["fail"] = False
        again = asyncio.ensure_future(kite.quote(["NSE:A"]))
        await _until(lambda: len(state["calls"]) == 2)
        state["gates"][1].set()
        return results, await again

    results, again = asyncio.run(bounded(run()))
    assert all(isinstance(r, KiteError) for r in results)
    assert again == {"NSE:A": {"last_price": 100.0}} and state["calls"][1] == ["NSE:A"]


# ── 3. history: no Kite call for the empty minutes of a closed market ────────────────────────────────────────────
class Bars:
    """SIMULATED Kite minute bars for Friday 23 Oct 09:15-15:29 (bars up to the clock only)."""

    def __init__(self):
        self.now, self.calls = FRI_AFTER, []

    async def fetch(self, start: datetime, end: datetime):
        self.calls.append((start, end))
        out, t = [], datetime(2026, 10, 23, 9, 15)
        while t < datetime(2026, 10, 23, 15, 30):
            if start <= t <= end and t <= self.now.replace(tzinfo=None):
                out.append([t.strftime("%Y-%m-%dT%H:%M:%S+0530"), 100, 101, 99, 100.5, 10])
            t += timedelta(minutes=1)
        return out


def _cache(bars: Bars, wall):
    return hd.HistoryDays(None, now=lambda: bars.now, wall=lambda: wall[0])


def test_a_closed_market_tail_read_never_asks_kite_for_the_empty_minutes():
    """Old code: the weekend tail read [last bar, now] asked Kite on every read (and the Friday-evening read asked up
    to 16:00 instead of the last bar that can exist)."""
    bars, wall = Bars(), [1000.0]
    cache = _cache(bars, wall)

    async def run():
        whole_day = await cache.get(1, "minute", datetime(2026, 10, 23, 9, 15), FRI_AFTER, False, bars.fetch)
        reads = []
        for now in (SAT, SAT + timedelta(hours=3), MON_EARLY):
            bars.now, wall[0] = now, wall[0] + 3 * 3600
            reads.append(await cache.get(1, "minute", datetime(2026, 10, 23, 15, 29), now, False, bars.fetch))
        return whole_day, reads

    whole_day, reads = asyncio.run(run())
    assert len(whole_day) == 375
    assert bars.calls == [(datetime(2026, 10, 23, 9, 15), datetime(2026, 10, 23, 15, 39, 59))]
    assert all([c[0] for c in r] == ["2026-10-23T15:29:00+0530"] for r in reads)
    assert cache.counters["hits"] == 3


def test_a_close_day_read_moments_after_the_close_rechecks_its_last_bars_once():
    """Bars fetched less than TODAY_TTL_SECONDS after they ended are re-read once (late corrections), then held."""
    bars, wall = Bars(), [1000.0]
    bars.now = datetime(2026, 10, 23, 15, 41, 5, tzinfo=IST)
    cache = _cache(bars, wall)

    async def run():
        await cache.get(1, "minute", datetime(2026, 10, 23, 9, 15), bars.now, False, bars.fetch)
        for now in (SAT, SAT + timedelta(hours=1)):
            bars.now, wall[0] = now, wall[0] + 3600
            await cache.get(1, "minute", datetime(2026, 10, 23, 15, 0), now, False, bars.fetch)

    asyncio.run(run())
    assert len(bars.calls) == 2 and bars.calls[1][1] == datetime(2026, 10, 23, 15, 39, 59)


def test_in_session_the_tail_is_still_asked_of_kite():
    bars, wall = Bars(), [1000.0]
    bars.now = FRI_LIVE
    cache = _cache(bars, wall)

    async def run():
        await cache.get(1, "minute", datetime(2026, 10, 23, 9, 15), FRI_LIVE, False, bars.fetch)
        bars.now, wall[0] = FRI_LIVE + timedelta(minutes=2), wall[0] + 120
        await cache.get(1, "minute", datetime(2026, 10, 23, 9, 15), bars.now, False, bars.fetch)

    asyncio.run(run())
    assert len(bars.calls) == 2                            # new bars can form: the tail is fetched


def test_last_possible_bar_end_is_inside_the_last_bar():
    close = datetime(2026, 10, 23, 15, 40, tzinfo=IST)
    assert hd.last_possible_bar_end("minute", close) == datetime(2026, 10, 23, 15, 39, 59)
    assert hd.last_possible_bar_end("60minute", close) == datetime(2026, 10, 23, 16, 14, 59)
    assert hd.last_possible_bar_end("day", close) == datetime(2026, 10, 23, 23, 59, 59)
    assert hd.last_possible_bar_end("minute", None) is None
