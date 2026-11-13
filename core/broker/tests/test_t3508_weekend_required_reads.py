"""T-3508 follow-up (coordinator 13 Nov 2026): the broker's REQUIRED start-up warm reads (the header's session checks
and the stored trade journal) must succeed off-market with no Kite session, so the warm does not hold readiness after
a weekend deploy. (The post-deploy check reads the broker's /api/broker/health, which does not wait for the warm;
deploy/docker/services.json.) Fixed clock Saturday 14 Nov 2026 12:00 IST (shared.session's one clock); no Kite
credential; the reads run through the real in-process getter. No network is reached: every outside source is a closed
local port or unset in the test environment."""
from __future__ import annotations

import asyncio
from datetime import datetime

from fastapi.testclient import TestClient

import shared.session
import shared.startup_warm as shared_warm
from src.services.startup_reads import BROKER_READS, OPTIONAL_READS

SATURDAY = datetime(2026, 11, 14, 12, 0, tzinfo=shared.session.IST)


def test_the_required_broker_reads_answer_on_a_saturday_with_no_kite(monkeypatch):
    monkeypatch.setattr(shared.session.SystemClock, "now", lambda self: SATURDAY)
    for name in ("ZERODHA_API_KEY", "ZERODHA_ACCESS_TOKEN", "KITE_API_KEY", "KITE_ACCESS_TOKEN"):
        monkeypatch.delenv(name, raising=False)
    required = tuple((n, p) for n, p in BROKER_READS if n not in OPTIONAL_READS)
    assert {n for n, _ in required} == {"session_today", "trade_journal"}
    from src.app_factory import create_app
    app = create_app()
    with TestClient(app) as client:
        warm = shared_warm.StartupWarm(30.0, required, service="broker")

        async def run():
            await asyncio.wait_for(warm.start(shared_warm.asgi_getter(app)), 30.0)
        client.portal.call(run)
        warm.stop()
    assert warm.ready() is True and warm.snapshot()["state"] == "warm", warm.snapshot()["reads"]
