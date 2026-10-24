"""T-968: the session-hours warm-up of the shared market-context cache (17 Oct: after > 120 s idle the first Desk open
waited ~6 s on a cold Insight for NIFTY + BANKNIFTY)."""
from __future__ import annotations

import asyncio
import copy
import inspect
from datetime import datetime, timedelta, timezone

import httpx

import market_schedule
from orchestrator import api as api_module
from orchestrator import market_context as mc

CFG = mc.load_config()
IN_SESSION = datetime(2026, 10, 6, 5, 0, tzinfo=timezone.utc)      # Tue 10:30 IST
AFTER_CLOSE = datetime(2026, 10, 6, 14, 30, tzinfo=timezone.utc)   # Tue 20:00 IST
BEFORE_OPEN = datetime(2026, 10, 6, 3, 0, tzinfo=timezone.utc)     # Tue 08:30 IST
WARM_START = datetime(2026, 10, 6, 3, 10, tzinfo=timezone.utc)     # Tue 08:40 IST (09:15 open - warm_lead_minutes 35)
JUST_BEFORE_WARM = datetime(2026, 10, 6, 3, 9, 59, tzinfo=timezone.utc)   # Tue 08:39:59 IST
HOLIDAY_0845 = datetime(2026, 10, 2, 3, 15, tzinfo=timezone.utc)   # Fri 2 Oct 2026 (Gandhi Jayanti) 08:45 IST
WEEKEND = datetime(2026, 10, 10, 5, 0, tzinfo=timezone.utc)        # Sat 10:30 IST


def insight_handler(seen: list[str]):
    from orchestrator.tests.test_market_context import analytics_fixture, chain_fixture, INDICES

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        path = request.url.path
        if request.url.port == 8005:
            return httpx.Response(404)
        if path.startswith("/api/oi/analytics/"):
            sym = path.rsplit("/", 1)[1]
            return httpx.Response(200, json=analytics_fixture(symbol=sym))
        if path.startswith("/api/market/option-chain/"):
            return httpx.Response(200, json=chain_fixture())
        if path == "/api/market/indices":
            return httpx.Response(200, json=INDICES)
        return httpx.Response(501, json={"detail": "NOT_IMPLEMENTED"})
    return handler


def service(seen, cfg=None):
    return mc.MarketContext(cfg or CFG, client_factory=lambda timeout: httpx.AsyncClient(
        transport=httpx.MockTransport(insight_handler(seen)), timeout=timeout))


def analytics_reads(seen) -> list[str]:
    return [u.rsplit("/", 1)[1] for u in seen if "/api/oi/analytics/" in u]


def test_market_context_warm_session_rule_from_market_schedule():
    sched = market_schedule.load()
    assert sched.is_trading_day(IN_SESSION.date()) is True, "fixture day must be a verified trading day"
    assert mc.in_session(IN_SESSION, sched) is True
    for closed in (AFTER_CLOSE, BEFORE_OPEN, WEEKEND, WARM_START):
        assert mc.in_session(closed, sched) is False, closed
    assert mc.warm_symbols() == ("NIFTY", "BANKNIFTY")


def test_market_context_warm_refreshes_inside_the_session_and_never_outside():
    seen: list[str] = []
    svc = service(seen)

    async def scenario():
        assert await mc.warm_once(svc, now=AFTER_CLOSE) == []
        assert await mc.warm_once(svc, now=WEEKEND) == []
        assert seen == [], "no Insight (hence no Kite) call outside the session"
        assert await mc.warm_once(svc, now=IN_SESSION) == ["NIFTY", "BANKNIFTY"]
        assert analytics_reads(seen) == ["NIFTY", "BANKNIFTY"], "one read per symbol, one after the other"

    asyncio.run(scenario())


def test_market_context_warm_first_read_after_the_worker_is_served_from_cache():
    seen: list[str] = []
    svc = service(seen)

    async def scenario():
        await mc.warm_once(svc, now=IN_SESSION)
        before = len(seen)
        nifty, bank = await asyncio.gather(svc.get("NIFTY"), svc.get("BANKNIFTY"))
        assert nifty["available"] and bank["available"]
        assert len(seen) == before, "the first Desk read after the warm-up makes no Insight call"
        # a reader that refreshed just now is not repeated by the next pass (younger than cache_seconds)
        await mc.warm_once(svc, now=IN_SESSION)
        assert len(seen) == before

    asyncio.run(scenario())


def test_market_context_warm_worker_loops_on_the_interval_and_stops_cleanly():
    seen: list[str] = []
    cfg = copy.deepcopy(CFG)
    cfg.update(cache_seconds=0, warm_interval_seconds=60)
    svc = service(seen, cfg)
    clock = {"now": IN_SESSION}
    naps: list[float] = []

    async def scenario():
        passes = asyncio.Event()

        async def sleep(seconds):
            naps.append(seconds)
            if len(naps) == 1:
                clock["now"] = AFTER_CLOSE          # the session ends between passes
            if len(naps) == 3:
                passes.set()
            await asyncio.sleep(0)

        task = asyncio.create_task(mc.warm_worker(svc, sleep=sleep, clock=lambda: clock["now"]))
        await asyncio.wait_for(passes.wait(), timeout=5)
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
        assert task.cancelled(), "the worker ends on cancellation (supervisor.stop)"
        assert naps[:3] == [60.0, 60.0, 60.0]
        assert analytics_reads(seen) == ["NIFTY", "BANKNIFTY"], "only the in-session pass read Insight"

    asyncio.run(scenario())


def test_market_context_warm_is_a_switchable_supervised_worker(monkeypatch):
    monkeypatch.delenv(mc.WARM_ENV, raising=False)
    assert mc.warm_enabled() is True, "default on (Docker)"
    monkeypatch.setenv(mc.WARM_ENV, "false")
    assert mc.warm_enabled() is False
    source = inspect.getsource(api_module)
    assert 'sv.spawn("market_context_warm"' in source and "_mctx.warm_enabled()" in source
    conftest = inspect.getsource(__import__("orchestrator.tests.conftest", fromlist=["x"]))
    assert 'MARKET_CONTEXT_WARM_ENABLED", "false"' in conftest


def test_readers_queued_behind_a_failed_refresh_share_its_answer_not_one_fetch_each(monkeypatch):
    """T-968 root cause (19 Oct live: market-context 1.5-6.7 s in session even in use). Old code: once the good answer
    was older than cache_seconds and Insight failed, each reader queued on the symbol lock ran its own fetch in turn
    (three readers: three sequential fetches). Now the failed fetch's answer (the last good one, marked) is shared."""
    from types import SimpleNamespace
    seen: list[str] = []
    good = insight_handler(seen)
    state = {"down": False, "t": 1000.0}

    def handler(request: httpx.Request) -> httpx.Response:
        if state["down"] and request.url.port != 8005:
            seen.append(str(request.url))
            return httpx.Response(502)
        return good(request)

    monkeypatch.setattr(mc, "time", SimpleNamespace(monotonic=lambda: state["t"]))
    svc = mc.MarketContext(CFG, client_factory=lambda timeout: httpx.AsyncClient(
        transport=httpx.MockTransport(handler), timeout=timeout))

    async def run():
        first = await svc._load("NIFTY")
        state["down"], state["t"] = True, state["t"] + float(CFG["cache_seconds"]) + 1
        answers = await asyncio.gather(*(svc._load("NIFTY") for _ in range(3)))
        return first, answers

    first, answers = asyncio.run(run())
    assert first["available"] is True
    assert len(analytics_reads(seen)) == 2                   # the first fetch + ONE failed refresh (old code: 1 + 3)
    assert all(a["available"] is True and a["cached"] is True and a["refresh_failed"] for a in answers)


def test_t1734_shared_failed_answer_reports_the_true_age_of_its_last_good_answer(monkeypatch):
    """T-1734 (review nit): the shared failed answer kept the cache_age_seconds it had when the fetch failed, so a reader
    served from it seconds later saw a frozen (too young) age. Now each read reports the age at read time."""
    from types import SimpleNamespace
    seen: list[str] = []
    good = insight_handler(seen)
    state = {"down": False, "t": 1000.0}

    def handler(request: httpx.Request) -> httpx.Response:
        if state["down"] and request.url.port != 8005:
            return httpx.Response(502)
        return good(request)

    monkeypatch.setattr(mc, "time", SimpleNamespace(monotonic=lambda: state["t"]))
    svc = mc.MarketContext(CFG, client_factory=lambda timeout: httpx.AsyncClient(
        transport=httpx.MockTransport(handler), timeout=timeout))
    ttl = float(CFG["cache_seconds"])
    assert ttl >= 2, "the fixture reads the shared failure inside its cache_seconds"

    async def run():
        await svc._load("NIFTY")                             # good at t=1000
        state["down"], state["t"] = True, 1000.0 + ttl + 1
        failed_now = await svc._load("NIFTY")                # the failed refresh: last good answer, ttl+1 s old
        state["t"] += 1                                      # still inside the failed answer's cache_seconds
        later = await svc._load("NIFTY")
        return failed_now, later

    failed_now, later = asyncio.run(run())
    assert failed_now["cache_age_seconds"] == int(ttl + 1)
    assert later["refresh_failed"] and later["cache_age_seconds"] == int(ttl + 2)   # old code: frozen at ttl + 1


def test_t1717_warm_up_starts_before_the_open_on_trading_days_only():
    """T-1717 (24 Oct: the cold start 08:45-09:15 cost 2.6-3.5 s every day). Old code: the first pass waited for the
    09:15 trading window, so every Desk open between 08:45 and 09:15 hit a cold Insight. Now the warm-up starts
    warm_lead_minutes (settings registry, 35) before the window the session schedule gives: 08:40 IST."""
    sched = market_schedule.load()
    assert CFG["warm_lead_minutes"] == 35
    window = sched.trading_window(WARM_START.date())
    lead = CFG["warm_lead_minutes"]
    assert sched.at(WARM_START.date(), window[0]) - WARM_START == timedelta(minutes=lead)
    assert mc.in_session(WARM_START, sched, lead) is True
    assert mc.in_session(JUST_BEFORE_WARM, sched, lead) is False
    assert mc.in_session(AFTER_CLOSE, sched, lead) is False
    assert sched.is_trading_day(HOLIDAY_0845.date()) is False, "fixture day must be an exchange holiday"
    assert mc.in_session(HOLIDAY_0845, sched, lead) is False
    assert mc.in_session(WEEKEND.replace(hour=3, minute=15), sched, lead) is False

    seen: list[str] = []
    svc = service(seen)

    async def scenario():
        assert await mc.warm_once(svc, now=JUST_BEFORE_WARM) == []
        assert await mc.warm_once(svc, now=HOLIDAY_0845) == []
        assert seen == [], "no Insight (hence no Kite) call before 08:40 or on a holiday"
        assert await mc.warm_once(svc, now=WARM_START) == ["NIFTY", "BANKNIFTY"]
        before = len(seen)
        nifty = await svc.get("NIFTY")       # the first Desk open at 08:45 is served from the warm cache
        assert nifty["available"] and len(seen) == before

    asyncio.run(scenario())
