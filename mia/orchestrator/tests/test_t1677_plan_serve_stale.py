"""T-1677 (24 Oct 2026, dev perf capture: the Dashboard's premarket-plan read 0.8-1.7 s; 0.08-0.18 s on the Desk a moment later).

Root cause: the router served a rebuilt-in-the-background plan only while it was younger than 120 s; the first read
after a quieter spell (the half-hourly probe, the owner opening the Dashboard) waited for a full build of 14 sources and
two session-outcome reports. The router now serves a plan up to PLAN_SERVE_STALE_S old at once, marked ``rebuilding``
with its own ``as_of`` (the page shows it as stale), while one background build replaces it. Fails on the old 120 s
window. Every source is SIMULATED."""
from __future__ import annotations

import asyncio
import time

from orchestrator import premarket_plan as pp
from orchestrator import premarket_plan_router


def test_a_plan_from_ten_minutes_ago_is_served_at_once_marked_rebuilding(monkeypatch):
    real_service = pp.PremarketPlanService
    captured = {}

    class Capture:
        def __init__(self, sources, **kwargs):
            captured.update(kwargs)

        async def plan(self):
            return {}

    monkeypatch.setattr(pp, "PremarketPlanService", Capture)
    premarket_plan_router.build_router(None, object(), None, None, None, None, market_context=object())
    window = captured["serve_while_rebuilding_seconds"]

    async def scenario():
        slow = {"on": False}

        async def contexts():
            if slow["on"]:
                await asyncio.sleep(0.4)
            return {}

        svc = real_service({"contexts": contexts}, serve_while_rebuilding_seconds=window)
        first = await svc.plan()
        svc._cached = (time.monotonic() - 600, svc._cached[1])   # the last read was ten minutes ago
        slow["on"] = True
        loop = asyncio.get_running_loop()
        t = loop.time()
        again = await svc.plan()
        took = loop.time() - t
        if svc._rebuild:
            await svc._rebuild
        return first, again, took

    first, again, took = asyncio.run(scenario())
    assert took < 0.2, f"a ten-minute-old plan waited {took:.2f} s for the rebuild (old window: 120 s)"
    assert again["rebuilding"] is True and again["as_of"] == first["as_of"]
