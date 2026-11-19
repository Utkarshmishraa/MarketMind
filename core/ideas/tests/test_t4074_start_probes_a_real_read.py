"""T-4074 (live 19 Nov 2026, every market-data restart 22:14-22:32): market data's /health answered in 0.1 s, so ideas'
passes started at once, but its first real reads took 2-10 s (the history store prepared itself behind them) and ideas'
reads timed out. The start gate now asks market data for a real read (the index list, the first read ideas' passes
make) and allows it its own, longer bound; a liveness read keeps the short one. Fixed clock, fakes, no network;
SIMULATED. Fails on the code before T-4074 (the gate asked /health)."""
from __future__ import annotations

import asyncio

import httpx

from ideas import startup_sources
from ideas.tests.test_runtime import make_settings
from ideas.tests.test_t3867_start_waits_for_sources import CLOSE, Clock


def test_market_data_is_asked_for_a_real_read_not_its_health(tmp_path):
    urls = dict(startup_sources.sources_of(make_settings(tmp_path / "o.sqlite3")))
    assert urls["market data"].endswith("/api/market/indices")          # old: .../health
    assert urls["the broker"].endswith("/health/live")


def test_a_real_read_gets_its_own_longer_bound_and_a_liveness_read_keeps_the_short_one():
    assert startup_sources.try_s("http://md:8004/api/market/indices") == startup_sources.READ_TRY_S
    assert startup_sources.try_s("http://b:8000/health/live") == startup_sources.TRY_S
    assert startup_sources.READ_TRY_S > startup_sources.TRY_S


def test_the_passes_wait_for_the_slow_first_read_although_the_liveness_answer_is_instant():
    clock = Clock(CLOSE)

    async def probe(url: str) -> bool:
        if url.endswith("/api/market/indices") and clock.t < 3.0:    # the first read still waits behind the store
            raise httpx.ReadTimeout("not yet")
        return True

    gate = startup_sources.SourcesGate((("market data", "http://md:8004/api/market/indices"),
                                        ("the broker", "http://b:8000/health/live")), 20.0, probe,
                                       monotonic=clock.monotonic, sleep=clock.sleep)
    passes: list[float] = []

    async def start() -> None:
        await gate.wait()
        passes.append(clock.t)
    asyncio.run(start())
    assert passes == [3.0] and gate.snapshot()["state"] == "ready"
