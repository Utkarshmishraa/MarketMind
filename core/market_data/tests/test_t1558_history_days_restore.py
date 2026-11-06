"""T-1558 (lead decision 25 Oct 2026): the nightly snapshot leaves out history_days.sqlite3, the refetchable day-piece
cache. A restore from such a snapshot must still give a working market-data service: it starts with the file missing,
answers history by asking Kite again, and refills the cache on disk so a later process needs no Kite call.
SIMULATED data root and SIMULATED Kite only (httpx MockTransport, fixed clock, temp folders, no network)."""
from __future__ import annotations

import asyncio
import sqlite3
from datetime import datetime

import httpx
import pytest

import kite_limiter
from data_backup import snapshot as sn
from market_data import history_days as hd
from market_data import kite as kite_mod
from market_data.kite import KiteClient
from market_data.tests.test_t1520_history_days import NOW, synthetic_bars


@pytest.fixture
def kite_calls(monkeypatch):
    monkeypatch.setattr(kite_mod, "read_session_credentials", lambda: ("SIMULATED-key", "SIMULATED-token"))

    async def acquire(_family):
        return None
    monkeypatch.setattr(kite_limiter, "acquire", acquire)
    calls = []

    async def handler(request: httpx.Request):
        params = dict(request.url.params)
        calls.append(params)
        bars = synthetic_bars(request.url.path.rsplit("/", 1)[1], datetime.fromisoformat(params["from"]),
                              datetime.fromisoformat(params["to"]))
        return httpx.Response(200, json={"status": "success", "data": {"candles": bars}})
    return calls, handler


def _client(cache_dir, handler) -> KiteClient:
    client = KiteClient(cache_dir, client=httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    client.candle_cache = hd.HistoryDays(cache_dir / "history_days.sqlite3", now=lambda: NOW)   # fixed clock
    return client


def test_restore_without_the_history_cache_starts_and_refills_it(tmp_path, kite_calls):
    calls, handler = kite_calls
    window = (datetime(2026, 10, 20, 9, 15), datetime(2026, 10, 22, 15, 29, 59))
    live = tmp_path / "data" / "insight-data-state"
    live.mkdir(parents=True)
    warm = asyncio.run(_client(live, handler).historical(5, "minute", *window, oi=False))   # the live cache is warm
    assert (live / "history_days.sqlite3").exists() and len(calls) == 1
    conn = sqlite3.connect(live / "instrument_master.sqlite3")                            # a kept market-data file
    conn.execute("CREATE TABLE t (id INTEGER PRIMARY KEY)")
    conn.commit()
    conn.close()

    sn.snapshot(tmp_path / "data", tmp_path / "snap")
    drill = sn.drill(tmp_path / "snap", tmp_path / "restored")
    restored = tmp_path / "restored" / "insight-data-state"
    assert drill["ok"] is True and (restored / "instrument_master.sqlite3").exists()
    assert not (restored / "history_days.sqlite3").exists()                               # left out of the backup

    after_restore = _client(restored, handler)                                            # the service starts
    again = asyncio.run(after_restore.historical(5, "minute", *window, oi=False))
    assert again == warm and len(calls) == 2                                              # refetched from Kite once
    assert (restored / "history_days.sqlite3").exists()
    after_restore.candle_cache.disk.pool.submit(lambda: None).result()                    # T-3019: saves not awaited
    assert after_restore.candle_cache.stats()["disk"]["bytes"] > 0                       # and stored again

    later = _client(restored, handler)                                                    # the next process
    assert asyncio.run(later.historical(5, "minute", *window, oi=False)) == warm and len(calls) == 2
