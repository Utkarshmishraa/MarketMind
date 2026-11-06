"""T-526: single-contract option quote for underlyings without a configured chain (F&O stocks). SIMULATED Kite."""
import asyncio
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from market_data import chain as chain_mod
from market_data.api import create_app
from market_data.chain import InsightData
from market_data.kite import KiteError
from market_data.options import IST
from market_data.snapshots import SnapshotStore

pytestmark = pytest.mark.timing   # T-1709: asserts wall-clock time; the release gate runs it in the serial phase

NOW = datetime(2026, 10, 5, 11, 0, tzinfo=IST)   # Monday, in session


class StockKite:
    """SIMULATED Kite: one stock option contract (RELIANCE) and one stock future; counts quote calls."""
    last_error = None

    def __init__(self):
        self.quotes: list[list[str]] = []

    async def instruments(self, exchange="NFO"):
        return [{"name": "RELIANCE", "instrument_type": "CE", "segment": "NFO-OPT", "expiry": "2026-10-27",
                 "strike": "1400.0", "tradingsymbol": "RELIANCE26OCT1400CE", "instrument_token": "1", "lot_size": "500"},
                {"name": "RELIANCE", "instrument_type": "FUT", "segment": "NFO-FUT", "expiry": "2026-10-27",
                 "strike": "0", "tradingsymbol": "RELIANCE26OCTFUT", "instrument_token": "2", "lot_size": "500"}]

    async def quote(self, names):
        self.quotes.append(list(names))
        return {n: {"last_price": 21.5, "ohlc": {"close": 20.0, "open": 20.5}, "oi": 1_250_000, "volume": 3_400_000,
                    "timestamp": "2026-10-05 10:59:58",
                    "depth": {"buy": [{"price": 21.4, "quantity": 500}], "sell": [{"price": 21.6, "quantity": 1000}]}}
                for n in names if n == "NFO:RELIANCE26OCT1400CE"}


def test_stock_option_quote_has_chain_leg_fields(monkeypatch, tmp_path):
    monkeypatch.setattr(chain_mod, "datetime", type("D", (datetime,), {"now": staticmethod(lambda tz=None: NOW)}))
    kite = StockKite()
    app = create_app(data=InsightData(kite, ttl=3.0), store=SnapshotStore(tmp_path / "s.db"), record=False)
    client = TestClient(app)
    body = client.get("/api/market/option-quote/RELIANCE26OCT1400CE").json()
    assert body["source"] == "KITE_LIVE" and body["provider"] == "KITE"
    assert body["timestamp"] == "2026-10-05T10:59:58+05:30"
    assert (body["tradingsymbol"], body["strike"], body["option_type"], body["expiry"], body["lot_size"]) == \
        ("RELIANCE26OCT1400CE", 1400.0, "CE", "2026-10-27", 500)
    leg = body["leg"]
    # the same field names ideas/ideas/liquidity.build_quote reads from a chain leg
    assert (leg["bidprice"], leg["askPrice"], leg["lastPrice"]) == (21.4, 21.6, 21.5)
    assert (leg["totalTradedVolume"], leg["openInterest"], leg["tradingsymbol"]) == (3_400_000, 1_250_000,
                                                                                      "RELIANCE26OCT1400CE")
    assert kite.quotes == [["NFO:RELIANCE26OCT1400CE"]]              # one instrument per Kite call
    client.get("/api/market/option-quote/RELIANCE26OCT1400CE")
    assert len(kite.quotes) == 1                                      # cached for the chain TTL


def test_unknown_or_non_option_symbol_is_400_without_a_kite_quote(monkeypatch, tmp_path):
    monkeypatch.setattr(chain_mod, "datetime", type("D", (datetime,), {"now": staticmethod(lambda tz=None: NOW)}))
    kite = StockKite()
    client = TestClient(create_app(data=InsightData(kite, ttl=0), store=SnapshotStore(tmp_path / "s.db"), record=False))
    for bad in ("NOPE26OCT100CE", "RELIANCE26OCTFUT", "bad symbol!"):
        response = client.get(f"/api/market/option-quote/{bad}")
        assert response.status_code == 400, bad
    assert kite.quotes == []


def test_quote_after_hours_is_labelled_closed(monkeypatch, tmp_path):
    evening = datetime(2026, 10, 5, 18, 0, tzinfo=IST)
    monkeypatch.setattr(chain_mod, "datetime", type("D", (datetime,), {"now": staticmethod(lambda tz=None: evening)}))
    client = TestClient(create_app(data=InsightData(StockKite(), ttl=0), store=SnapshotStore(tmp_path / "s.db"),
                                   record=False))
    assert client.get("/api/market/option-quote/RELIANCE26OCT1400CE").json()["source"] == "KITE_CLOSED"


class ManyKite(StockKite):
    """SIMULATED Kite: 40 stock option contracts plus the RELIANCE ones."""
    async def instruments(self, exchange="NFO"):
        return await super().instruments(exchange) + [
            {"name": f"STOCK{i}", "instrument_type": "PE", "segment": "NFO-OPT", "expiry": "2026-10-27", "strike": "100",
             "tradingsymbol": f"STOCK{i}26OCT100PE", "instrument_token": str(100 + i), "lot_size": "1000"}
            for i in range(40)]

    async def quote(self, names):
        self.quotes.append(list(names))
        return {n: {"last_price": 5.0, "oi": 10, "volume": 20, "timestamp": "2026-10-05 10:59:58",
                    "depth": {"buy": [{"price": 4.9, "quantity": 1}], "sell": [{"price": 5.1, "quantity": 1}]}}
                for n in names}


def test_batch_route_is_one_kite_call_and_invalid_symbols_never_reach_kite(monkeypatch, tmp_path):
    monkeypatch.setattr(chain_mod, "datetime", type("D", (datetime,), {"now": staticmethod(lambda tz=None: NOW)}))
    kite = ManyKite()
    client = TestClient(create_app(data=InsightData(kite, ttl=3.0), store=SnapshotStore(tmp_path / "s.db"), record=False))
    stocks = [f"STOCK{i}26OCT100PE" for i in range(40)]
    body = client.get("/api/market/option-quotes", params={"ts": ",".join(stocks + ["NOPE26OCT1CE", "RELIANCE26OCTFUT"])}).json()
    assert len(kite.quotes) == 1 and sorted(kite.quotes[0]) == sorted(f"NFO:{s}" for s in stocks)
    assert sorted(body["quotes"]) == sorted(stocks) and body["source"] == "KITE_LIVE" and body["provider"] == "KITE"
    assert [i["tradingsymbol"] for i in body["invalid"]] == ["NOPE26OCT1CE", "RELIANCE26OCTFUT"]
    one = body["quotes"]["STOCK726OCT100PE"]
    assert (one["lot_size"], one["option_type"], one["leg"]["bidprice"], one["leg"]["askPrice"]) == (1000, "PE", 4.9, 5.1)
    # cached per symbol: the single route and an overlapping batch reuse it; only the new symbol goes to Kite
    assert client.get("/api/market/option-quote/STOCK726OCT100PE").json() == one and len(kite.quotes) == 1
    client.get("/api/market/option-quotes", params={"ts": "STOCK126OCT100PE,RELIANCE26OCT1400CE"})
    assert kite.quotes[1:] == [["NFO:RELIANCE26OCT1400CE"]]


def test_batch_route_passes_a_reader_bound_on_its_wait(monkeypatch, tmp_path):
    """T-2893: ?max_wait_ms bounds a first sight's wait for its Kite fetch (old: the parameter was ignored and the request
    waited up to OPTION_QUOTE_WAIT); without it the wait is the route's default, as before."""
    monkeypatch.setattr(chain_mod, "datetime", type("D", (datetime,), {"now": staticmethod(lambda tz=None: NOW)}))
    data = InsightData(ManyKite(), ttl=3.0)
    client = TestClient(create_app(data=data, store=SnapshotStore(tmp_path / "s.db"), record=False))
    seen = []
    real = data.option_quotes

    async def spy(symbols, wait=None):
        seen.append(wait)
        return await real(symbols, wait=wait)
    monkeypatch.setattr(data, "option_quotes", spy)
    assert client.get("/api/market/option-quotes", params={"ts": "STOCK126OCT100PE", "max_wait_ms": 350}).status_code == 200
    assert client.get("/api/market/option-quotes", params={"ts": "STOCK126OCT100PE"}).status_code == 200
    assert seen == [0.35, None]
    assert client.get("/api/market/option-quotes", params={"ts": "STOCK126OCT100PE", "max_wait_ms": 2001}).status_code == 422


def test_batch_route_limits(monkeypatch, tmp_path):
    monkeypatch.setattr(chain_mod, "datetime", type("D", (datetime,), {"now": staticmethod(lambda tz=None: NOW)}))
    kite = ManyKite()
    client = TestClient(create_app(data=InsightData(kite, ttl=0), store=SnapshotStore(tmp_path / "s.db"), record=False))
    assert client.get("/api/market/option-quotes", params={"ts": ""}).status_code == 400
    too_many = ",".join(f"X{i}26OCT100CE" for i in range(101))
    assert client.get("/api/market/option-quotes", params={"ts": too_many}).status_code == 400
    only_bad = client.get("/api/market/option-quotes", params={"ts": "NOPE26OCT1CE"}).json()
    assert only_bad["quotes"] == {} and only_bad["source"] is None and kite.quotes == []


# ── T-526 re-land: load bounds (the first deploy queued ~50 one-symbol batches behind the 1/s quote limiter) ─────

def _now(monkeypatch):
    monkeypatch.setattr(chain_mod, "datetime", type("D", (datetime,), {"now": staticmethod(lambda tz=None: NOW)}))


def test_contract_kite_has_no_quote_for_is_cached_as_missing(monkeypatch):
    _now(monkeypatch)

    class NoQuoteKite(ManyKite):
        async def quote(self, names):
            self.quotes.append(list(names))
            return {}                                          # Kite lists the contract but returns no quote
    kite = NoQuoteKite()
    data = InsightData(kite, ttl=3.0)
    first = asyncio.run(data.option_quotes(["STOCK126OCT100PE", "STOCK226OCT100PE"]))
    assert first["missing"] == ["STOCK126OCT100PE", "STOCK226OCT100PE"] and first["quotes"] == {}
    assert first["pending"] == []
    again = asyncio.run(data.option_quotes(["STOCK126OCT100PE", "STOCK226OCT100PE"]))
    assert again["missing"] == first["missing"] and len(kite.quotes) == 1   # not re-requested within the TTL


class SlowKite(ManyKite):
    """SIMULATED Kite whose /quote is held until released (the live limiter queue)."""
    def __init__(self):
        super().__init__()
        self.release = None

    async def quote(self, names):
        self.quotes.append(list(names))
        self.release = self.release or asyncio.Event()
        await self.release.wait()
        return {n: {"last_price": 5.0, "oi": 10, "volume": 20, "timestamp": "2026-10-05 10:59:58",
                    "depth": {"buy": [{"price": 4.9, "quantity": 1}], "sell": [{"price": 5.1, "quantity": 1}]}}
                for n in names}


def test_a_batch_never_queues_behind_a_slow_fetch(monkeypatch):
    _now(monkeypatch)
    kite = SlowKite()
    data = InsightData(kite, ttl=3.0)

    async def run():
        loop = asyncio.get_running_loop()
        t0 = loop.time()
        a, b = await asyncio.gather(data.option_quotes(["STOCK126OCT100PE"], wait=0.05),
                                    data.option_quotes(["STOCK126OCT100PE", "STOCK226OCT100PE"], wait=0.05))
        elapsed = loop.time() - t0
        assert elapsed < 1.0                                    # bounded wait, no queue behind the held Kite call
        assert a["pending"] == ["STOCK126OCT100PE"] and a["quotes"] == {}
        assert b["pending"] == ["STOCK126OCT100PE", "STOCK226OCT100PE"]
        # one Kite call in flight; T-1295: the second caller's miss joined it instead of waiting for its own call
        assert kite.quotes == [["NFO:STOCK126OCT100PE", "NFO:STOCK226OCT100PE"]]
        kite.release.set()
        await asyncio.sleep(0)
        await asyncio.sleep(0)
        later = await data.option_quotes(["STOCK126OCT100PE"], wait=0.05)
        assert list(later["quotes"]) == ["STOCK126OCT100PE"] and later["pending"] == []
        assert len(kite.quotes) == 1                            # the background fetch filled the cache
    asyncio.run(run())


def test_an_expired_quote_is_served_while_its_refetch_runs(monkeypatch):
    """T-792 (live 15 Oct): every 10 s TTL boundary turned each card into 'Insight is still fetching this quote' for a
    read, because the expired body was dropped before the (rate-limited, ~2-3 s) refetch finished. The last body is
    served with its own timestamp until OPTION_QUOTE_SERVE_STALE; the refetch still runs once."""
    _now(monkeypatch)
    kite = SlowKite()
    data = InsightData(kite, ttl=3.0)

    async def run():
        first = asyncio.create_task(data.option_quotes(["STOCK126OCT100PE"], wait=1.0))
        await asyncio.sleep(0)
        await asyncio.sleep(0)
        kite.release.set()
        assert list((await first)["quotes"]) == ["STOCK126OCT100PE"]
        key = "optquote:STOCK126OCT100PE"
        at, body = data._cache[key]
        data._cache[key] = (at - 15.0, body)                     # past the 10 s TTL, inside the 60 s serve window
        kite.release = asyncio.Event()                           # hold the refetch
        again = await data.option_quotes(["STOCK126OCT100PE"], wait=0.05)
        assert again["pending"] == [] and again["quotes"]["STOCK126OCT100PE"]["timestamp"] == body["timestamp"]
        await asyncio.sleep(0)                                   # T-2194: answered before the started fetch first runs
        assert len(kite.quotes) == 2                             # the refetch was started
        data._cache[key] = (at - 120.0, body)                    # beyond the serve window: no longer served
        old = await data.option_quotes(["STOCK126OCT100PE"], wait=0.05)
        assert old["quotes"] == {} and old["pending"] == ["STOCK126OCT100PE"]
        kite.release.set()
        await asyncio.sleep(0)
    asyncio.run(run())


def test_a_failed_kite_fetch_is_not_retried_within_the_ttl(monkeypatch):
    _now(monkeypatch)

    class DownKite(ManyKite):
        async def quote(self, names):
            self.quotes.append(list(names))
            raise KiteError("Kite is rate limiting", "DISCONNECTED")
    kite = DownKite()
    data = InsightData(kite, ttl=3.0)
    for _ in range(3):
        with pytest.raises(KiteError):
            asyncio.run(data.option_quotes(["STOCK126OCT100PE"]))
    assert len(kite.quotes) == 1


def test_single_route_pending_is_503(monkeypatch, tmp_path):
    _now(monkeypatch)
    data = InsightData(ManyKite(), ttl=3.0)

    async def pending(symbols, wait=None):
        return {"source": None, "provider": "KITE", "quotes": {}, "invalid": [], "missing": [], "pending": list(symbols)}
    monkeypatch.setattr(data, "option_quotes", pending)
    client = TestClient(create_app(data=data, store=SnapshotStore(tmp_path / "s.db"), record=False))
    assert client.get("/api/market/option-quote/STOCK126OCT100PE").status_code == 503


def test_t1289_a_listed_fractional_strike_is_quoted_not_invalid(monkeypatch):
    """Live 22 Oct 09:53: WIPRO26NOV192.5CE is in Kite's NFO list (half-rupee strike) but the tradingsymbol rule had no
    '.', so option-quotes answered 'not an option contract in the Kite NFO instrument list'. SIMULATED Kite."""
    _now(monkeypatch)

    class HalfStrikeKite(StockKite):
        async def instruments(self, exchange="NFO"):
            return [{"name": "WIPRO", "instrument_type": "CE", "segment": "NFO-OPT", "expiry": "2026-11-23",
                     "strike": "192.5", "tradingsymbol": "WIPRO26NOV192.5CE", "instrument_token": "7", "lot_size": "3000"}]

        async def quote(self, names):
            self.quotes.append(list(names))
            return {n: {"last_price": 3.1, "oi": 9000, "volume": 30000, "timestamp": "2026-10-05 10:59:58",
                        "depth": {"buy": [{"price": 3.05, "quantity": 3000}], "sell": [{"price": 3.15, "quantity": 3000}]}}
                    for n in names}
    kite = HalfStrikeKite()
    body = asyncio.run(InsightData(kite, ttl=3.0).option_quotes(["WIPRO26NOV192.5CE", "WIPRO26NOV192.5.5CE"]))
    assert list(body["quotes"]) == ["WIPRO26NOV192.5CE"] and body["quotes"]["WIPRO26NOV192.5CE"]["strike"] == 192.5
    assert kite.quotes == [["NFO:WIPRO26NOV192.5CE"]]
    assert [i["tradingsymbol"] for i in body["invalid"]] == ["WIPRO26NOV192.5.5CE"]   # still checked against the list


# ── T-1295: one started fetch refreshes every contract recently asked for (live 22 Oct: ~50 cards, served-stale
# bodies aging past the 60 s gate because each fetch carried only its starter's misses) ─────────────────────────

class _Clock:
    """A fake monotonic clock for chain.py (asyncio's own loop clock is untouched); every other time.* is real."""
    def __init__(self):
        import time as real
        self._real, self.now = real, 1_000.0

    def monotonic(self):
        return self.now

    def __getattr__(self, name):
        return getattr(self._real, name)


def _stock(i):
    return f"STOCK{i}26OCT100PE"


def test_t1295_two_callers_with_different_misses_share_one_kite_call(monkeypatch):
    """Before: caller A's fetch carried only A's miss; B waited for it, then started a second Kite call for its own."""
    _now(monkeypatch)
    kite = ManyKite()
    data = InsightData(kite, ttl=3.0)

    async def run():
        return await asyncio.gather(data.option_quotes([_stock(1)], wait=1.0),
                                    data.option_quotes([_stock(2), _stock(3)], wait=1.0))
    a, b = asyncio.run(run())
    assert len(kite.quotes) == 1
    assert sorted(kite.quotes[0]) == sorted(f"NFO:{_stock(i)}" for i in (1, 2, 3))
    assert list(a["quotes"]) == [_stock(1)] and sorted(b["quotes"]) == [_stock(2), _stock(3)]
    assert a["pending"] == b["pending"] == []


def test_t1295_expired_cached_contracts_are_refreshed_in_the_same_call(monkeypatch):
    """Before: a fetch started for STOCK4 left STOCK1-3 (expired, served stale) for their own later, separate calls."""
    _now(monkeypatch)
    clock = _Clock()
    monkeypatch.setattr(chain_mod, "time", clock)
    kite = ManyKite()
    data = InsightData(kite, ttl=3.0)
    old = [_stock(i) for i in (1, 2, 3)]
    asyncio.run(data.option_quotes(old))
    clock.now += 15.0                                     # past the 10 s TTL, inside the 60 s serve-stale window
    asyncio.run(data.option_quotes([_stock(4)]))
    assert len(kite.quotes) == 2
    assert kite.quotes[1][0] == f"NFO:{_stock(4)}"        # the starter's miss first
    assert sorted(kite.quotes[1]) == sorted(f"NFO:{s}" for s in old + [_stock(4)])
    again = asyncio.run(data.option_quotes(old))          # already refreshed: no further Kite call
    assert sorted(again["quotes"]) == old and len(kite.quotes) == 2
    clock.now += 61.0                                     # nobody asked for STOCK1-3 within the window: forgotten
    asyncio.run(data.option_quotes([_stock(5)]))
    assert kite.quotes[2] == [f"NFO:{_stock(5)}"]


def test_t1295_a_fetch_is_capped_and_keeps_the_starters_misses(monkeypatch):
    _now(monkeypatch)
    monkeypatch.setattr(chain_mod, "OPTION_QUOTE_FETCH_MAX", 5)
    kite = ManyKite()
    data = InsightData(kite, ttl=3.0)

    async def run():
        await asyncio.gather(data.option_quotes([_stock(i) for i in range(0, 3)], wait=1.0),
                             data.option_quotes([_stock(i) for i in range(10, 20)], wait=1.0))
    asyncio.run(run())
    first = kite.quotes[0]
    assert len(first) == 5 and first[:3] == [f"NFO:{_stock(i)}" for i in range(0, 3)]
    assert all(len(call) <= 5 for call in kite.quotes)    # never over the cap (one Kite /quote call each)


def test_t1295_kite_quote_calls_per_minute_with_many_pollers(monkeypatch):
    """Budget accounting: 10 pollers x 4 distinct contracts, every 10.5 s for a minute (the cache expires each cycle).
    Before: one Kite /quote call per poller per cycle (60 calls, more than the 0.8/s shared budget can serve with the
    index and stock quotes); now one call per cycle covering all 40 contracts."""
    _now(monkeypatch)
    clock = _Clock()
    monkeypatch.setattr(chain_mod, "time", clock)
    kite = ManyKite()
    data = InsightData(kite, ttl=3.0)
    pollers = [[_stock(p * 4 + k) for k in range(4)] for p in range(10)]

    async def cycle():
        return await asyncio.gather(*(data.option_quotes(symbols, wait=1.0) for symbols in pollers))
    for _ in range(6):
        results = asyncio.run(cycle())
        assert all(r["pending"] == [] and len(r["quotes"]) == 4 for r in results)
        clock.now += 10.5
    assert len(kite.quotes) == 6 and all(len(call) == 40 for call in kite.quotes)
