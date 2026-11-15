"""T-2600: the minute Recorder and its half-minute refresh build their chains TOGETHER, so the chains' Kite /quote reads
meet in the shared T-1716 batches (kite.quote) instead of costing their own calls one symbol after another.

Live 2 Nov 2026 (in session): option-quotes p95 2.0 s (= its wait cap), option-context p95 1.3-3.8 s, the quote budget
NEAR_LIMIT. Every quote reader shares the 0.8/s Kite quote budget with the Recorder, whose sequential minute pass made
~16 /quote calls (~20 s of that budget) every minute. SIMULATED Kite (an httpx mock transport answering every name with
a fixed body), the shared limiter stubbed, a temporary snapshots.db; no Kite, no sleeps."""
from __future__ import annotations

import asyncio
from datetime import date, datetime

import httpx
import pytest

from market_data import kite as kite_mod
from market_data import snapshots
from market_data.chain import InsightData
from market_data.options import IST

SYMBOLS = ("NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY")
EXPIRIES = [date(2026, 10, 6), date(2026, 10, 13)]
AT = datetime(2026, 10, 5, 11, 0, 5, tzinfo=IST)              # Mon 5 Oct 2026: a verified session, market open


def _body(name: str) -> dict:
    """A fixed quote per name (the same answer whichever batch carries it)."""
    seed = sum(map(ord, name)) % 97
    price = 24000.0 if name.startswith("NSE:") else 50.0 + seed
    return {"last_price": price, "ohlc": {"open": price, "high": price + 1, "low": price - 1, "close": price - 2},
            "oi": 1000 * (seed + 1), "volume": 10 * seed, "timestamp": "2026-10-05 11:00:00",
            "depth": {"buy": [{"price": price - 0.5, "quantity": 50}], "sell": [{"price": price + 0.5, "quantity": 50}]}}


@pytest.fixture
def kite(tmp_path, monkeypatch):
    monkeypatch.setattr(kite_mod, "read_session_credentials", lambda: ("SIMULATED-key", "SIMULATED-token"))

    async def no_wait(_family):
        return None
    monkeypatch.setattr("kite_limiter.acquire", no_wait)
    calls: list[list[str]] = []

    async def handler(request):
        names = request.url.params.get_list("i")
        calls.append(names)
        await asyncio.sleep(0)
        return httpx.Response(200, json={"status": "success", "data": {n: _body(n) for n in names}})

    def make():
        return KiteAndCalls(kite_mod.KiteClient(tmp_path, client=httpx.AsyncClient(transport=httpx.MockTransport(handler))),
                            calls)
    return make


class KiteAndCalls:
    def __init__(self, client, calls):
        self.client, self.calls = client, calls


def _data(client) -> InsightData:
    data = InsightData(client)

    async def contracts(root, exchange="NFO"):
        rows = [{"expiry": e.isoformat(), "strike": float(k), "instrument_type": side, "lot_size": 75,
                 "tradingsymbol": f"{root}{e:%y%m%d}{k}{side}", "instrument_token": f"{root}-{e}-{k}-{side}"}
                for e in EXPIRIES for k in range(22000, 26001, 100) for side in ("CE", "PE")]
        return EXPIRIES, rows
    data._root_contracts = contracts
    data._ensure_prev_oi = lambda *_a: None                    # previous-session OI: not what this test measures
    return data


def _rows(store) -> dict:
    out = {}
    for symbol in SYMBOLS:
        for head in store.chain_headers(symbol, [AT.date().isoformat()]):
            key = (symbol, head["expiry"], head["at"], head["spot"], head["atm"])
            out[key] = store.chain_rows(symbol, ids=[head["id"]])[head["id"]]
    return out


def test_the_minute_pass_shares_quote_batches_and_records_the_same_chains(kite, tmp_path, monkeypatch):
    monkeypatch.setattr(snapshots, "SYMBOLS", SYMBOLS)
    k = kite()
    store = snapshots.SnapshotStore(tmp_path / "together.db")
    saved = asyncio.run(snapshots.Recorder(_data(k.client), store).record_once(AT))
    together = len(k.calls)

    # the reference: the same chains built one symbol after another (the old minute pass), each saved
    ref_kite = kite()
    ref_kite.calls.clear()
    ref_store = snapshots.SnapshotStore(tmp_path / "sequential.db")
    ref = _data(ref_kite.client)
    minute = AT.replace(second=0)

    async def sequential():
        for symbol in SYMBOLS:
            near = await ref.option_chain(symbol, recorded=True)
            second = await ref.option_chain(symbol, near["expiry_list"][1], recorded=True)
            for chain in (near, second):
                ref_store.save_chain(minute, chain)
        await ref.indices()
    asyncio.run(sequential())
    one_by_one = len(ref_kite.calls)

    assert saved == 2 * len(SYMBOLS)
    assert _rows(store) == _rows(ref_store) and len(_rows(store)) == 8      # the same recorded chains
    # old code: one /quote call per index quote and per chain's options (13 here); together: index names in one
    # batch, the near chains' options in one, the next expiries' in one, the index list's names in at most one more
    assert one_by_one >= 12
    assert together <= 4
    assert store.summary(AT.date().isoformat())["index_minutes"] == 1


def test_the_half_minute_refresh_rebuilds_the_read_chains_together(kite):
    k = kite()
    data = _data(k.client)

    async def run():
        for symbol in SYMBOLS:
            await data.option_chain(symbol, recorded=True)          # the minute builds (one by one here: setup)
            await data.option_chain_served(symbol)                  # each chain is being read
        for key in list(data._cache):
            stamp, value = data._cache[key]
            data._cache[key] = (stamp - 10.0, value)                # past the 3 s TTL
        for name in list(k.client._quote_cache):
            k.client._quote_cache.pop(name)                         # quotes past QUOTE_CACHE_TTL
        k.calls.clear()
        refreshed = await data.refresh_read_chains()
        return refreshed, len(k.calls)

    refreshed, calls = asyncio.run(run())
    assert len(refreshed) == len(SYMBOLS)
    # old code: awaited each rebuild before starting the next (index + options call per chain: 8); together: 2
    assert calls <= 2
