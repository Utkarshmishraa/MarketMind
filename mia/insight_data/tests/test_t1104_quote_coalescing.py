"""T-1104: Dashboard and Insight share Kite's quote budget; requests are mocked throughout."""
from __future__ import annotations

import asyncio
import httpx

from insight_data import kite as kite_mod
from insight_data.kite import KiteClient


class Clock:
    now = 100.0

    def monotonic(self):
        return self.now


def _client(tmp_path, monkeypatch, handler):
    monkeypatch.setattr(kite_mod, "read_session_credentials", lambda: ("SIMULATED-key", "SIMULATED-token"))
    monkeypatch.setattr("kite_limiter.acquire", _no_wait)
    transport = httpx.MockTransport(handler)
    return KiteClient(tmp_path, client=httpx.AsyncClient(transport=transport))


async def _no_wait(_family):
    return None


def test_overlapping_concurrent_requests_share_one_batch_and_each_gets_its_symbols(tmp_path, monkeypatch):
    calls = []

    def handler(request):
        symbols = request.url.params.get_list("i")
        calls.append(symbols)
        return httpx.Response(200, json={"status": "success", "data": {
            symbol: {"last_price": float(i + 100)} for i, symbol in enumerate(symbols)
        }})

    kite = _client(tmp_path, monkeypatch, handler)

    async def run():
        first, overlapping = await asyncio.gather(
            kite.quote(["NSE:A", "NSE:B"]), kite.quote(["NSE:B", "NSE:C"]),
        )
        return first, overlapping

    first, overlapping = asyncio.run(run())
    assert calls == [["NSE:A", "NSE:B", "NSE:C"]]   # T-1716: one batch (was one call per reader: [A, B], [C])
    assert set(first) == {"NSE:A", "NSE:B"}
    assert set(overlapping) == {"NSE:B", "NSE:C"}


def test_identical_concurrent_requests_collapse_to_one_kite_call(tmp_path, monkeypatch):
    calls = []
    gate = asyncio.Event()

    async def handler(request):
        symbols = request.url.params.get_list("i")
        calls.append(symbols)
        await gate.wait()
        return httpx.Response(200, json={"status": "success", "data": {
            symbol: {"last_price": 101.0} for symbol in symbols
        }})

    kite = _client(tmp_path, monkeypatch, handler)

    async def run():
        requests = [asyncio.create_task(kite.quote(["NSE:A"])) for _ in range(5)]
        for _ in range(100):                     # bounded: the shared batch runs as its own task (T-1716)
            if calls:
                break
            await asyncio.sleep(0)
        assert calls == [["NSE:A"]]
        gate.set()
        return await asyncio.gather(*requests)

    results = asyncio.run(run())
    assert calls == [["NSE:A"]]
    assert all(result == {"NSE:A": {"last_price": 101.0}} for result in results)


def test_quote_cache_expires_after_short_ttl(tmp_path, monkeypatch):
    clock, calls = Clock(), []
    monkeypatch.setattr(kite_mod.time, "monotonic", clock.monotonic)

    def handler(request):
        calls.append(request.url.query)
        return httpx.Response(200, json={"status": "success", "data": {"NSE:A": {"last_price": len(calls)}}})

    kite = _client(tmp_path, monkeypatch, handler)

    async def run():
        first = await kite.quote(["NSE:A"])
        cached = await kite.quote(["NSE:A"])
        clock.now += kite_mod.QUOTE_CACHE_TTL + 0.01
        refreshed = await kite.quote(["NSE:A"])
        return first, cached, refreshed

    first, cached, refreshed = asyncio.run(run())
    assert len(calls) == 2
    assert first == cached == {"NSE:A": {"last_price": 1}}
    assert refreshed == {"NSE:A": {"last_price": 2}}
