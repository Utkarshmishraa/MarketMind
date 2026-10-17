"""T-951: Insight data latency root causes, SIMULATED Kite only (no network, fake clock, no sleeps).

15-16 Oct (observability copy): every Kite call of the process went through ONE lock that was held while the shared
limiter made a quote call wait ~1.25 s, so historical candle requests queued behind quote calls (p50 2.6 s, p90 4.9 s;
the orchestrator's 5 s reads timed out), and every option-chain read past the 3 s TTL rebuilt the chain inline
(p50 5.6 s, 56 % over 5 s)."""
from __future__ import annotations

import asyncio
from datetime import datetime
from types import SimpleNamespace

import httpx
import pytest

import kite_limiter
from insight_data import chain as chain_mod
from insight_data import kite as kite_mod
from insight_data import providers as prov
from insight_data.chain import InsightData
from insight_data.kite import KiteClient, KiteError
from insight_data.providers import KiteProvider, SelectionStore, SourceRouter
from insight_data.tests.test_insight_data import NOW, FakeKite


# ── per-family Kite queue ─────────────────────────────────────────────────────────────────────────────────────────

def _client(tmp_path, monkeypatch, acquire):
    monkeypatch.setattr(kite_mod, "credentials", lambda: ("SIMULATED-key", "SIMULATED-token"))
    monkeypatch.setattr(kite_mod, "MIN_INTERVAL", 0.0)
    monkeypatch.setattr(kite_limiter, "acquire", acquire)

    def handler(request: httpx.Request):
        if "/instruments/historical/" in request.url.path:
            return httpx.Response(200, json={"status": "success", "data": {"candles": [["2026-10-15T09:15:00+0530", 1, 1, 1, 1, 0]]}})
        return httpx.Response(200, json={"status": "success", "data": {"NSE:INDIA VIX": {"last_price": 11.0}}})
    return KiteClient(tmp_path, client=httpx.AsyncClient(transport=httpx.MockTransport(handler)))


def test_a_quote_waiting_for_its_limiter_slot_does_not_hold_back_historical_calls(tmp_path, monkeypatch):
    """Old code: the historical call queued behind the quote call's limiter wait (one process-wide lock)."""
    granted: list[str] = []

    async def run():
        historical_done = asyncio.Event()

        async def acquire(family):
            granted.append(family)
            if family == "quote":
                await historical_done.wait()   # the quote budget is busy until the candle read has completed

        kite = _client(tmp_path, monkeypatch, acquire)
        quote = asyncio.ensure_future(kite.quote(["NSE:INDIA VIX"]))
        await asyncio.sleep(0)                 # the quote call is now waiting for its slot
        candles = await asyncio.wait_for(
            kite.historical(256265, "5minute", datetime(2026, 10, 15, 9, 15), datetime(2026, 10, 15, 10, 0)), 2.0)
        historical_done.set()
        return candles, await asyncio.wait_for(quote, 2.0)

    candles, quotes = asyncio.run(run())
    assert candles and quotes == {"NSE:INDIA VIX": {"last_price": 11.0}}
    assert granted == ["quote", "historical"]   # the shared limiter is still asked for every call, per family


def test_calls_of_one_family_still_go_one_at_a_time(tmp_path, monkeypatch):
    active, peak = {"n": 0}, {"n": 0}

    async def acquire(family):
        active["n"] += 1
        peak["n"] = max(peak["n"], active["n"])
        await asyncio.sleep(0)
        active["n"] -= 1

    kite = _client(tmp_path, monkeypatch, acquire)

    async def run():
        await asyncio.gather(*(kite.quote(["NSE:INDIA VIX"]) for _ in range(4)))

    asyncio.run(run())
    assert peak["n"] == 1


# ── option chain served while it is rebuilt ───────────────────────────────────────────────────────────────────────

class Clock:
    def __init__(self):
        self.t = 1000.0

    def monotonic(self):
        return self.t


class GatedKite(FakeKite):
    """SIMULATED Kite whose option /quote calls can be held open, and counted."""

    def __init__(self):
        self.gate: asyncio.Event | None = None
        self.option_quote_calls = 0
        self.fail = False

    async def quote(self, names):
        if any(n.startswith("NFO:") for n in names):
            self.option_quote_calls += 1
            if self.gate is not None:
                await self.gate.wait()
            if self.fail:
                raise KiteError("Kite request failed: ReadTimeout", "DISCONNECTED")
        return await super().quote(names)


@pytest.fixture
def setup(monkeypatch, tmp_path):
    monkeypatch.setattr(chain_mod, "datetime", type("D", (datetime,), {"now": staticmethod(lambda tz=None: NOW)}))
    monkeypatch.setattr(prov, "credentials", lambda: ("key", "token"))
    clock = Clock()
    monkeypatch.setattr(chain_mod, "time", SimpleNamespace(monotonic=clock.monotonic))
    kite = GatedKite()
    data = InsightData(kite, ttl=3.0)
    router = SourceRouter([KiteProvider(data)], SelectionStore(tmp_path / "sources.json"))
    return clock, kite, data, router


def test_an_expired_chain_is_served_at_once_while_one_background_rebuild_runs(setup):
    """Old code: the read past the TTL waited for the inline Kite rebuild (here: forever -> wait_for times out)."""
    clock, kite, data, router = setup

    async def run():
        first = await router.option_chain("NIFTY")             # nothing cached: this read builds (as before)
        assert kite.option_quote_calls == 1 and first["built_at"] == NOW.isoformat()
        kite.gate = asyncio.Event()                             # Kite is now slow
        clock.t += 10                                           # past the 3 s TTL, inside CHAIN_SERVE_STALE
        served = await asyncio.wait_for(router.option_chain("NIFTY"), 1.0)
        task = data._refresh_tasks["chain:NIFTY:"]
        again = await asyncio.wait_for(router.option_chain("NIFTY"), 1.0)
        assert data._refresh_tasks["chain:NIFTY:"] is task     # the second reader joined the same rebuild
        kite.gate.set()
        await task
        fresh = await router.option_chain("NIFTY")             # inside the TTL of the rebuilt chain: no Kite call
        return first, served, again, kite.option_quote_calls - 1, fresh

    first, served, again, rebuilds_started, fresh = asyncio.run(run())
    assert served["timestamp"] == first["timestamp"]           # the chain's own Kite stamp, never restamped
    assert served["cache_age_seconds"] == 10.0 and served["refresh_error"] is None
    assert again["cache_age_seconds"] == 10.0
    assert rebuilds_started == 1                               # one background rebuild, not one per reader
    assert fresh["cache_age_seconds"] == 0.0                   # the rebuilt chain replaced the old one


def test_a_failed_rebuild_is_reported_and_an_old_chain_fails_closed(setup):
    clock, kite, data, router = setup

    async def run():
        await router.option_chain("NIFTY")
        kite.fail = True
        clock.t += 5
        served = await router.option_chain("NIFTY")             # old chain answered, rebuild runs and fails
        await data._refresh_tasks["chain:NIFTY:"]
        after = await router.option_chain("NIFTY")
        calls = kite.option_quote_calls
        clock.t += chain_mod.CHAIN_SERVE_STALE                  # now too old to serve: the read waits and fails
        with pytest.raises(KiteError):
            await router.option_chain("NIFTY")
        return served, after, calls

    served, after, calls = asyncio.run(run())
    assert served["refresh_error"] is None
    assert after["refresh_error"] == "KiteError: Kite request failed: ReadTimeout"
    assert calls == 2                                           # a failed rebuild is not retried inside the TTL


def test_the_minute_recorder_still_waits_for_a_fresh_chain(setup):
    clock, kite, data, _ = setup

    async def run():
        await data.option_chain("NIFTY")
        clock.t += 10
        await data.option_chain("NIFTY")                        # past the TTL: rebuilt inline, never served stale
        return kite.option_quote_calls

    assert asyncio.run(run()) == 2
