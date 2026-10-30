"""T-1967 (live 30 Oct 09:55: option-quotes p95 2.0 s; 36 of 55 refused strike-probe sides were only late quotes): a
reader whose contracts were not in the Kite fetch already running waited for that fetch and only THEN started its own,
so two waits in a row ran past the 2.0 s cap and it answered 'pending'. Now (mia/single_flight.py, the one rule of
market-data's option-quote and /quotes fetches and decisions' Insight batches) it joins only a fetch that covers its
misses and starts exactly one fetch for the rest at once. SIMULATED Kite, fixed clock, no network, no orders."""
import asyncio
from datetime import datetime

from insight_data import chain as chain_mod
from insight_data.chain import InsightData
from insight_data.options import IST

NOW = datetime(2026, 10, 5, 11, 0, tzinfo=IST)   # Monday, in session


class HeldKite:
    """SIMULATED Kite: 40 stock option contracts; each /quote call is held until the test releases it."""

    def __init__(self):
        self.calls: list[list[str]] = []
        self.release: list[asyncio.Event] = []

    async def instruments(self, exchange="NFO"):
        return [{"name": f"STOCK{i}", "instrument_type": "PE", "segment": "NFO-OPT", "expiry": "2026-10-27",
                 "strike": "100", "tradingsymbol": f"STOCK{i}26OCT100PE", "instrument_token": str(100 + i),
                 "lot_size": "1000"} for i in range(40)]

    async def quote(self, names):
        self.calls.append(list(names))
        gate = asyncio.Event()
        self.release.append(gate)
        await gate.wait()
        return {n: {"last_price": 5.0, "oi": 10, "volume": 20, "timestamp": "2026-10-05 10:59:58",
                    "depth": {"buy": [{"price": 4.9, "quantity": 1}], "sell": [{"price": 5.1, "quantity": 1}]}}
                for n in names}


def _stock(i):
    return f"STOCK{i}26OCT100PE"


async def _settle():
    for _ in range(5):
        await asyncio.sleep(0)


def test_new_misses_beside_a_foreign_fetch_start_one_kite_call_at_once(monkeypatch):
    """Old code: B's STOCK2 was not in A's running fetch, so B waited for A's fetch first (one Kite call in flight) and
    only after it landed sent its own: two waits in a row. Now B's own fetch is in flight beside A's at once."""
    monkeypatch.setattr(chain_mod, "datetime", type("D", (datetime,), {"now": staticmethod(lambda tz=None: NOW)}))
    kite = HeldKite()
    data = InsightData(kite, ttl=3.0)

    async def run():
        a = asyncio.create_task(data.option_quotes([_stock(1)], wait=5.0))
        await _settle()
        assert kite.calls == [[f"NFO:{_stock(1)}"]]                   # A's fetch picked its batch and is held by Kite
        b = asyncio.create_task(data.option_quotes([_stock(1), _stock(2)], wait=5.0))
        await _settle()
        # exactly one new Kite call, for the miss no fetch covered, sent without waiting for A's fetch
        assert kite.calls == [[f"NFO:{_stock(1)}"], [f"NFO:{_stock(2)}"]]
        c = asyncio.create_task(data.option_quotes([_stock(2), _stock(1)], wait=5.0))
        await _settle()
        assert len(kite.calls) == 2                                    # covered misses: no new call
        for gate in kite.release:
            gate.set()
        got_a, got_b, got_c = await asyncio.gather(a, b, c)
        assert list(got_a["quotes"]) == [_stock(1)] and got_a["pending"] == []
        assert sorted(got_b["quotes"]) == [_stock(1), _stock(2)] and got_b["pending"] == []
        assert sorted(got_c["quotes"]) == [_stock(1), _stock(2)] and len(kite.calls) == 2
    asyncio.run(run())


def test_rest_quotes_use_the_same_single_flight(monkeypatch):
    """/quotes (REST bodies the stream does not hold) follow the one rule: a covered name joins, a new one starts one."""
    monkeypatch.setattr(chain_mod, "datetime", type("D", (datetime,), {"now": staticmethod(lambda tz=None: NOW)}))
    kite = HeldKite()
    data = InsightData(kite, ttl=3.0)

    async def run():
        a = asyncio.create_task(data._rest_quotes(["NSE:INFY"], 5.0))
        await _settle()
        b = asyncio.create_task(data._rest_quotes(["NSE:INFY", "NSE:TCS"], 5.0))
        c = asyncio.create_task(data._rest_quotes(["NSE:INFY"], 5.0))
        await _settle()
        assert kite.calls == [["NSE:INFY"], ["NSE:TCS"]]               # TCS once, INFY joined (no second INFY call)
        for gate in kite.release:
            gate.set()
        (got_a, _), (got_b, _), (got_c, _) = await asyncio.gather(a, b, c)
        assert list(got_a) == ["NSE:INFY"] and sorted(got_b) == ["NSE:INFY", "NSE:TCS"] and list(got_c) == ["NSE:INFY"]
    asyncio.run(run())
