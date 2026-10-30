"""T-1520: one market-data owner, so no history is fetched twice. SIMULATED Kite only (httpx MockTransport that
serves synthetic minute / day bars for whatever range it is asked, fixed clocks, no network, no sleeps).

Old code (T-1173 window cache): every distinct (from, to) was its own key, so overlapping windows, a contained
window and a restarted process all asked Kite again; the server's identical concurrent position reads each made their
own Kite call; the per-process MIN_INTERVAL spacer and a lock held across the HTTP call sat on top of the shared
limiter; the limits were code constants."""
from __future__ import annotations

import asyncio
import threading
from datetime import date, datetime, timedelta

import httpx
import pytest

import kite_limiter
from insight_data import history_days as hd
from insight_data import kite as kite_mod
from insight_data.kite import KiteClient
from insight_data.options import IST

NOW = datetime(2026, 10, 23, 11, 0, 30, tzinfo=IST)          # Friday, in session
TRADING_DAYS = {date(2026, 10, d) for d in (13, 14, 15, 16, 19, 20, 21, 22, 23)}   # synthetic calendar (no weekend)


def synthetic_bars(interval: str, start: datetime, end: datetime) -> list[list]:
    """Every bar a Kite answer would hold for open in [start, end] (bars up to the forming one of NOW)."""
    out = []
    if interval == "day":
        d = start.date()
        while d <= end.date():
            if d in TRADING_DAYS and d < NOW.date() + timedelta(days=1):
                out.append([f"{d.isoformat()}T00:00:00+0530", 100, 101, 99, 100.5, 1000])
            d += timedelta(days=1)
        return out
    step = timedelta(minutes=hd.BAR_MINUTES[interval])
    d = start.date()
    while d <= end.date():
        if d in TRADING_DAYS:
            t = datetime(d.year, d.month, d.day, 9, 15)
            while t < datetime(d.year, d.month, d.day, 15, 30):
                if start <= t <= end and t <= NOW.replace(tzinfo=None):
                    out.append([t.strftime("%Y-%m-%dT%H:%M:%S+0530"), 100, 101, 99, 100.5, 10])
                t += step
        d += timedelta(days=1)
    return out


async def until(condition, steps: int = 2000) -> None:
    """Let the loop (and the disk worker thread) run until ``condition()`` holds; bounded, fails instead of hanging."""
    for _ in range(steps):
        if condition():
            return
        await asyncio.sleep(0.001)
    raise AssertionError("condition not reached")


@pytest.fixture
def kite(tmp_path, monkeypatch):
    monkeypatch.setattr(kite_mod, "read_session_credentials", lambda: ("SIMULATED-key", "SIMULATED-token"))

    async def acquire(_family):
        return None
    monkeypatch.setattr(kite_limiter, "acquire", acquire)
    state = {"calls": [], "gate": None}

    async def handler(request: httpx.Request):
        interval = request.url.path.rsplit("/", 1)[1]
        params = dict(request.url.params)
        state["calls"].append(params)
        if state["gate"] is not None:
            await state["gate"].wait()
        start = datetime.fromisoformat(params["from"])
        end = datetime.fromisoformat(params["to"])
        return httpx.Response(200, json={"status": "success", "data": {"candles": synthetic_bars(interval, start, end)}})

    def make(path=tmp_path / "history_days.sqlite3"):
        client = KiteClient(tmp_path, client=httpx.AsyncClient(transport=httpx.MockTransport(handler)))
        client.candle_cache = hd.HistoryDays(path, now=lambda: NOW)
        return client
    return make, state


def _days(first: int, last: int, to: str = "15:29:59") -> tuple[datetime, datetime]:
    return datetime(2026, 10, first, 9, 15), datetime.fromisoformat(f"2026-10-{last:02d} {to}")


def test_two_concurrent_identical_requests_make_one_kite_call(kite):
    make, state = kite
    client = make()

    async def run():
        state["gate"] = asyncio.Event()
        reads = [asyncio.ensure_future(client.historical(5, "minute", *_days(20, 22), oi=False)) for _ in range(2)]
        await until(lambda: client.candle_cache.stats()["coalesced"] == 1)    # the second read waits on the first
        state["gate"].set()
        return await asyncio.gather(*reads)
    first, second = asyncio.run(run())
    assert first == second and len(first) == 3 * 375
    assert len(state["calls"]) == 1 and client.candle_cache.stats()["coalesced"] == 1


def test_a_concurrent_request_contained_in_one_in_flight_shares_its_kite_call(kite):
    """Old: (20 Oct .. 22 Oct) and (21 Oct .. 22 Oct) were two keys -> two Kite calls even while the first was running."""
    make, state = kite
    client = make()

    async def run():
        state["gate"] = asyncio.Event()
        wide = asyncio.ensure_future(client.historical(5, "minute", *_days(20, 22), oi=False))
        await until(lambda: len(state["calls"]) == 1)                         # the wide read is at Kite
        inner = asyncio.ensure_future(client.historical(5, "minute", *_days(21, 22), oi=False))
        await until(lambda: client.candle_cache.stats()["coalesced"] == 1)
        state["gate"].set()
        return await asyncio.gather(wide, inner)
    wide, inner = asyncio.run(run())
    assert len(state["calls"]) == 1
    assert inner == wide[375:] and len(inner) == 2 * 375


def test_overlapping_windows_do_not_refetch_held_days(kite):
    """Old: a 5-day window after a 3-day one asked Kite for all five days again."""
    make, state = kite
    client = make()

    async def run():
        three = await client.historical(5, "minute", *_days(20, 22), oi=False)
        five = await client.historical(5, "minute", *_days(16, 22), oi=False)     # 16, 19 missing (17/18 weekend)
        later = await client.historical(5, "minute", *_days(19, 21), oi=False)    # wholly held
        return three, five, later
    three, five, later = asyncio.run(run())
    assert len(state["calls"]) == 2
    assert state["calls"][1] == {"from": "2026-10-16 09:15:00", "to": "2026-10-19 23:59:59", "oi": "0"}
    assert five[-len(three):] == three and len(five) == 5 * 375 and len(later) == 3 * 375
    stats = client.candle_cache.stats()
    assert stats["hits"] == 1 and stats["day_piece_hits"] >= 3 + 3


def test_restart_with_a_warm_day_cache_makes_no_kite_call(kite):
    make, state = kite
    first = make()
    window = _days(19, 22)
    before = asyncio.run(first.historical(5, "minute", *window, oi=False))
    assert len(state["calls"]) == 1
    restarted = make()                                   # a new process: empty memory, same disk file
    after = asyncio.run(restarted.historical(5, "minute", *window, oi=False))
    assert after == before and len(state["calls"]) == 1
    stats = restarted.candle_cache.stats()
    assert stats["disk_loads"] == 4 and stats["upstream_calls"] == 0 and stats["disk"]["bytes"] > 0


def test_today_keeps_completed_bars_only_and_asks_only_for_new_ones(kite):
    make, state = kite
    client = make()
    start = datetime(2026, 10, 23, 9, 15)

    async def run():
        a = await client.historical(5, "minute", start, datetime(2026, 10, 23, 10, 59, 59), oi=False)
        b = await client.historical(5, "minute", datetime(2026, 10, 21, 9, 15), datetime(2026, 10, 23, 10, 59, 59),
                                    oi=False)
        c = await client.historical(5, "minute", start, NOW.replace(tzinfo=None), oi=False)   # holds the forming bar
        return a, b, c
    a, b, c = asyncio.run(run())
    assert len(a) == 105 and len(b) == 2 * 375 + 105 and len(c) == 106          # 09:15 .. 11:00 (forming) = 106
    assert [call["from"] for call in state["calls"]] == ["2026-10-23 09:15:00", "2026-10-21 09:15:00",
                                                         "2026-10-23 11:00:00"]
    assert state["calls"][1]["to"] == "2026-10-22 23:59:59"                    # today's held bars not asked again
    piece = client.candle_cache._pieces[("5", "minute", 0, date(2026, 10, 23))]
    assert piece.hi == datetime(2026, 10, 23, 10, 59, 59)                      # the forming 11:00 bar never stored


def test_recent_bars_of_today_are_read_again_after_the_ttl(kite):
    make, state = kite
    client = make()
    wall = {"t": 1000.0}
    client.candle_cache._wall = lambda: wall["t"]
    window = (datetime(2026, 10, 23, 9, 15), datetime(2026, 10, 23, 10, 59, 59))
    asyncio.run(client.historical(5, "minute", *window, oi=False))
    asyncio.run(client.historical(5, "minute", *window, oi=False))
    assert len(state["calls"]) == 1                                            # fresh: served
    wall["t"] += hd.TODAY_TTL_SECONDS + 1
    asyncio.run(client.historical(5, "minute", *window, oi=False))
    assert len(state["calls"]) == 2
    assert state["calls"][1]["from"] == "2026-10-23 10:55:00"                  # only bars that ended < 5 min before


def test_an_empty_answer_is_stored_only_for_a_known_instrument(kite):
    make, state = kite
    client = make()
    window = (datetime(2026, 10, 17, 9, 15), datetime(2026, 10, 18, 15, 29, 59))   # a weekend: Kite answers []
    asyncio.run(client.historical(9, "minute", *window, oi=False))
    asyncio.run(client.historical(9, "minute", *window, oi=False))
    assert len(state["calls"]) == 2 and client.candle_cache.stats()["empty_not_stored"] == 2
    asyncio.run(client.historical(9, "minute", datetime(2026, 10, 16, 9, 15), datetime(2026, 10, 18, 15, 29, 59),
                                  oi=False))                                   # now known: the weekend is held empty
    asyncio.run(client.historical(9, "minute", *window, oi=False))
    assert len(state["calls"]) == 3


def test_oi_and_interval_are_separate_pieces(kite):
    make, state = kite
    client = make()

    async def run():
        await client.historical(5, "minute", *_days(22, 22), oi=False)
        await client.historical(5, "minute", *_days(22, 22), oi=True)
        await client.historical(5, "5minute", *_days(22, 22), oi=False)
        await client.historical(5, "day", datetime(2026, 10, 13), datetime(2026, 10, 22, 23, 59, 59), oi=False)
        await client.historical(5, "day", datetime(2026, 10, 15), datetime(2026, 10, 21, 23, 59, 59), oi=False)
    asyncio.run(run())
    assert len(state["calls"]) == 4                                            # the second day window is held


def test_disk_is_bounded_least_recently_used_first(tmp_path):
    tick = {"t": 0.0}

    def clock():
        tick["t"] += 1.0
        return tick["t"]
    store = hd.DiskStore(tmp_path / "h.sqlite3", max_bytes=3_000, clock=clock)
    candles = [[f"2026-10-{d:02d}T09:15:00+0530", 1, 2, 3, 4, 5] for d in range(1, 2)]
    for k in range(40):
        piece = hd.Piece(datetime(2026, 10, 1), datetime(2026, 10, 1, 23, 59, 59), datetime(2026, 10, 1, 23, 59, 59),
                         0.0, candles)
        store.save((str(k), "minute", 0), {date(2026, 10, 1): piece})
    assert store.bytes <= 3_000 and store.evicted > 0
    assert store.load(("39", "minute", 0), date(2026, 10, 1), date(2026, 10, 1))       # the newest stays
    assert not store.load(("0", "minute", 0), date(2026, 10, 1), date(2026, 10, 1))    # the oldest went first


# ── one queue per endpoint class, the limiter in one place ───────────────────────────────────────────────────────

def test_limits_come_from_the_one_cited_config_file():
    assert kite_limiter.LIMITS == {"quote": (1.0, 0.8), "historical": (3.0, 2.5), "other": (10.0, 8.0)}
    assert kite_limiter.LIMITS_SOURCE["url"] == "https://kite.trade/docs/connect/v3/exceptions/"
    assert kite_limiter.LIMITS_SOURCE["retrieved"] == "2026-10-23"
    assert "2026-10-23" in kite_limiter.usage(now=0.0)["limits_source"]
    assert not hasattr(kite_mod, "MIN_INTERVAL")                               # no second spacer in market-data


def test_the_limiter_queues_callers_instead_of_refusing_them(tmp_path, monkeypatch):
    monkeypatch.setenv("MIA_KITE_LIMITER_DIR", str(tmp_path / "limiter"))
    monkeypatch.setenv("KITE_LIMIT_HISTORICAL_PER_SECOND", "50")               # 20 ms apart: a fast test
    granted, errors = [], []

    def worker():
        try:
            granted.append(kite_limiter.acquire_sync("historical"))
        except Exception as exc:          # pragma: no cover - the assertion below reports it
            errors.append(exc)
    threads = [threading.Thread(target=worker) for _ in range(12)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(10)
    assert not errors and len(granted) == 12
    gaps = [b - a for a, b in zip(sorted(granted), sorted(granted)[1:])]
    assert min(gaps) >= 0.02 - 0.002                                           # every caller waited for its slot


def test_a_slow_kite_answer_does_not_hold_the_next_grant_of_its_class(tmp_path, monkeypatch):
    """Old: the family lock was held across the HTTP call, so the next historical grant waited for the slow answer."""
    monkeypatch.setattr(kite_mod, "read_session_credentials", lambda: ("SIMULATED-key", "SIMULATED-token"))
    order: list[str] = []

    async def acquire(family):
        order.append(f"grant {family}")
    monkeypatch.setattr(kite_limiter, "acquire", acquire)
    async def run():
        slow, reached = asyncio.Event(), asyncio.Event()

        async def handler(request: httpx.Request):
            if request.url.params["to"].startswith("2026-10-20"):
                order.append("slow answer waiting")
                reached.set()
                await slow.wait()
            return httpx.Response(200, json={"status": "success", "data": {"candles": []}})
        client = KiteClient(tmp_path, client=httpx.AsyncClient(transport=httpx.MockTransport(handler)))
        first = asyncio.ensure_future(client.historical(1, "minute", *_days(20, 20), oi=False))
        await asyncio.wait_for(reached.wait(), 2.0)                            # the first call is at Kite now
        second = asyncio.ensure_future(client.historical(2, "minute", *_days(21, 21), oi=False))
        await asyncio.wait_for(second, 2.0)                                    # done while the first still waits
        slow.set()
        await first
        return client
    client = asyncio.run(run())
    assert order[:3] == ["grant historical", "slow answer waiting", "grant historical"]
    assert client.queue_granted == {"historical": 2}


def test_the_engine_no_longer_takes_a_second_shared_history_slot():
    """Old: signal_engine.warmup.RateLimiter(shared_family='historical') reserved a Kite slot for each engine read,
    and market-data reserved another for the same read."""
    import inspect

    from signal_engine import warmup
    assert "shared_family" not in inspect.signature(warmup.RateLimiter).parameters
    assert "import kite_limiter" not in inspect.getsource(warmup)


def test_t2273_a_read_to_now_joins_the_in_flight_call_reaching_the_same_forming_bar(kite):
    """Live 30 Oct (T-2273): two readers of one token asked "today up to now" a few seconds apart; the second's ``to``
    lay past the in-flight call's by seconds inside the same forming minute, so it made a second Kite call for the same
    bars. Old code: 2 Kite calls. Now the second joins the first and selects the same bars."""
    make, state = kite
    client = make()
    start = datetime(2026, 10, 23, 9, 15)

    async def run():
        state["gate"] = asyncio.Event()
        first = asyncio.ensure_future(client.historical(5, "minute", start, datetime(2026, 10, 23, 11, 0, 10), oi=False))
        await until(lambda: len(state["calls"]) == 1)                         # the first read is at Kite
        second = asyncio.ensure_future(client.historical(5, "minute", start, datetime(2026, 10, 23, 11, 0, 20), oi=False))
        await until(lambda: client.candle_cache.stats()["coalesced"] == 1)
        state["gate"].set()
        return await asyncio.gather(first, second)
    first, second = asyncio.run(run())
    assert len(state["calls"]) == 1
    assert first == second and second[-1][0].startswith("2026-10-23T11:00:00")   # through the forming 11:00 bar


def test_t2273_a_read_reaching_a_later_bar_still_makes_its_own_call(kite):
    make, state = kite
    client = make()
    start = datetime(2026, 10, 23, 9, 15)

    async def run():
        state["gate"] = asyncio.Event()
        first = asyncio.ensure_future(client.historical(5, "minute", start, datetime(2026, 10, 23, 10, 58, 10), oi=False))
        await until(lambda: len(state["calls"]) == 1)
        second = asyncio.ensure_future(client.historical(5, "minute", start, datetime(2026, 10, 23, 11, 0, 20), oi=False))
        await until(lambda: len(state["calls"]) == 2)                         # a later bar: not in the first answer
        state["gate"].set()
        return await asyncio.gather(first, second)
    first, second = asyncio.run(run())
    assert first[-1][0].startswith("2026-10-23T10:58:00") and second[-1][0].startswith("2026-10-23T11:00:00")
