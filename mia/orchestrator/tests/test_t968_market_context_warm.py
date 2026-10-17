"""T-968: the session-hours warm-up of the shared market-context cache (17 Oct: after > 120 s idle the first Desk open
waited ~6 s on a cold Insight for NIFTY + BANKNIFTY)."""
from __future__ import annotations

import asyncio
import copy
import inspect
from datetime import datetime, timezone

import httpx

import market_schedule
from orchestrator import api as api_module
from orchestrator import market_context as mc

CFG = mc.load_config()
IN_SESSION = datetime(2026, 10, 6, 5, 0, tzinfo=timezone.utc)      # Tue 10:30 IST
AFTER_CLOSE = datetime(2026, 10, 6, 14, 30, tzinfo=timezone.utc)   # Tue 20:00 IST
BEFORE_OPEN = datetime(2026, 10, 6, 3, 0, tzinfo=timezone.utc)     # Tue 08:30 IST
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
    for closed in (AFTER_CLOSE, BEFORE_OPEN, WEEKEND):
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
