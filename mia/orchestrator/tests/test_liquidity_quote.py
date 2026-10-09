"""T-278 / T-318 (R-092): live liquidity quote at approval, from the Insight chain (cached, single in-flight)."""
import asyncio
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient

from orchestrator.api import create_app
from orchestrator.ideas import liquidity
from orchestrator.ideas.store import IdeaStore
from orchestrator.tests.test_runtime import make_settings

LIMITS = {"max_bid_ask_spread_percent": 2.0, "min_option_volume": 100, "min_option_oi": 500}
NOW = datetime(2026, 10, 6, 5, 0, tzinfo=timezone.utc)
CONTRACT = {"label": "X 27 OCT 100 CE", "tradingsymbol": "X26OCT100CE", "option_type": "CE", "lot_size": 1000,
            "expiry_display": "27 Oct 2026"}


def leg(bid=9.9, ask=10.0, volume=200_000, oi=900_000, symbol="X26OCT100CE"):
    return {"tradingsymbol": symbol, "bidprice": bid, "askPrice": ask, "lastPrice": 10.0,
            "totalTradedVolume": volume, "openInterest": oi}


def chain(ce=None, source="KITE_LIVE", ts="2026-10-06T04:59:30+00:00", lot=None):
    return {"symbol": "X", "source": source, "timestamp": ts, "lot_size": lot,
            "strikes": [{"strikePrice": 100.0, "CE": ce if ce is not None else leg(), "PE": {}}]}


def test_units_are_converted_to_lots_before_comparing():
    # 200,000 units / lot 1000 = 200 lots (>= 100); 900,000 units = 900 lots (>= 500). Raw units alone would pass
    # a 'units' reading of the limit too, so prove the opposite: 90,000 units is only 90 lots and is THIN.
    ok = liquidity.build_quote(chain(), CONTRACT, LIMITS, NOW)
    assert ok["verdict"] == "OK" and ok["volume_lots"] == 200 and ok["oi_lots"] == 900 and ok["lot_size"] == 1000
    assert ok["volume_units"] == 200_000 and ok["spread_pct"] == 1.01
    thin = liquidity.build_quote(chain(ce=leg(volume=90_000)), CONTRACT, LIMITS, NOW)
    assert thin["verdict"] == "THIN" and thin["volume_lots"] == 90
    assert any("volume 90 lots below minimum 100" in r for r in thin["reasons"])


def test_wide_spread_and_low_oi_are_thin_with_reasons():
    q = liquidity.build_quote(chain(ce=leg(bid=9.0, ask=10.0, oi=100_000)), CONTRACT, LIMITS, NOW)
    assert q["verdict"] == "THIN" and len(q["reasons"]) == 2
    assert liquidity.block_reason(q).startswith("Liquidity THIN: spread 10.53% above maximum 2%")


@pytest.mark.parametrize("bad", [
    {"chain": None},                                                   # Insight unreachable
    {"chain": chain(source="DEMO")},                                   # not a live feed
    {"chain": chain(ts="2026-10-06T04:50:00+00:00")},                  # stale
    {"chain": chain(ce=leg(symbol="OTHER"))},                          # contract not in the chain
    {"chain": chain(ce=leg(bid=None))},                                # one-sided
    {"chain": chain(ce=leg(volume=None))},                             # missing volume
    {"chain": chain(), "contract": {**CONTRACT, "lot_size": None}},    # lot unknown (chain lot None)
    {"chain": chain(), "contract": {"label": "no symbol"}},            # no contract
])
def test_unusable_quote_is_no_quote_and_blocks(bad):
    q = liquidity.build_quote(bad["chain"], bad.get("contract", CONTRACT), LIMITS, NOW)
    assert q["verdict"] == "NO_QUOTE" and q["reasons"] and liquidity.block_reason(q).startswith("Liquidity NO_QUOTE")


def test_chain_lot_size_is_used_when_the_contract_has_none():
    q = liquidity.build_quote(chain(lot=1000), {**CONTRACT, "lot_size": None}, LIMITS, NOW)
    assert q["verdict"] == "OK" and q["lot_size"] == 1000


def test_ok_quote_has_no_block_reason():
    assert liquidity.block_reason(liquidity.build_quote(chain(), CONTRACT, LIMITS, NOW)) is None


class FakeClient:
    def __init__(self, calls, body, delay=0.0, fail=False):
        self.calls, self.body, self.delay, self.fail = calls, body, delay, fail

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    async def get(self, url):
        self.calls.append(url)
        await asyncio.sleep(self.delay)
        if self.fail:
            raise RuntimeError("down")
        return type("R", (), {"status_code": 200, "json": lambda s: self.body})()


@pytest.fixture(autouse=True)
def clean_cache(monkeypatch):
    liquidity.CACHE.clear()
    monkeypatch.setenv("INSIGHT_OPTION_BASE_URL", "http://127.0.0.1:8004")
    monkeypatch.setenv("IDEAS_QUOTE_TTL_SECONDS", "10")
    yield
    liquidity.CACHE.clear()


def test_concurrent_readers_share_one_request_and_the_ttl_cache_serves_the_rest():
    calls = []
    factory = lambda timeout: FakeClient(calls, chain(), delay=0.05)

    async def run():
        return await asyncio.gather(*[liquidity.fetch_chain("X", "2026-10-27", factory) for _ in range(5)])
    results = asyncio.run(run())
    assert len(calls) == 1 and all(r is results[0] for r in results)
    assert calls[0] == "http://127.0.0.1:8004/api/market/option-chain/X?expiry=2026-10-27"
    asyncio.run(liquidity.fetch_chain("X", "2026-10-27", factory))
    assert len(calls) == 1                                      # TTL cache hit
    liquidity.CACHE.clear()
    asyncio.run(liquidity.fetch_chain("X", "2026-10-27", factory))
    assert len(calls) == 2


def test_insight_failure_is_no_quote_and_is_cached_for_the_ttl():
    calls = []
    factory = lambda timeout: FakeClient(calls, None, fail=True)
    q = asyncio.run(liquidity.option_quote("X", CONTRACT, LIMITS, factory))
    asyncio.run(liquidity.option_quote("X", CONTRACT, LIMITS, factory))
    # one chain read + one single-contract read (T-526), both cached for the TTL
    assert q["verdict"] == "NO_QUOTE" and len(calls) == 2
    assert q["reasons"] == ["Insight has no quote for X26OCT100CE: Insight not reachable (RuntimeError)"]


def test_expiry_is_taken_from_the_contract_display_date():
    assert liquidity._expiry_iso({"expiry_display": "27 Oct 2026"}) == "2026-10-27"
    assert liquidity._expiry_iso({"expiry": "2026-10-27"}) == "2026-10-27"
    assert liquidity._expiry_iso({}) is None


def test_approve_is_blocked_without_a_liquid_quote_and_the_card_shows_it(tmp_path, monkeypatch):
    from orchestrator.ideas import monitor
    from orchestrator.ideas.series import IST
    monkeypatch.setattr(monitor, "clock", lambda: datetime(2026, 10, 5, 10, 35, tzinfo=IST))
    settings = make_settings(tmp_path / "orchestrator.sqlite3", insight=False)
    store = IdeaStore(settings.database_path, "LIVE")
    store.initialize()
    store.inbox.accept(event_id="liq-1", source="IDEAS", category="OPTION_IDEA", title="NEW IDEA · X",
                       message="SIMULATED test idea", symbol="X", event_at="2026-10-05T10:30:00+05:30",
                       payload={"idea_id": "i-liq", "kind": "OPTION", "event_type": "IDEA", "price": 10.0,
                                "contract": CONTRACT, "detail": {"stop": 8.0, "targets": [10.5, 11.0, 12.0]}})
    state = {"chain": None}

    async def fake_chain(symbol, expiry, client_factory=None):
        return state["chain"]

    async def no_contract_quote(tradingsymbol, client_factory=None):
        return None, "SIMULATED: no single-contract quote"
    monkeypatch.setattr(liquidity, "fetch_chain", fake_chain)
    monkeypatch.setattr(liquidity, "fetch_contract_quote", no_contract_quote)
    with TestClient(create_app(settings)) as client:
        item = client.get("/api/orchestrator/inbox").json()["items"][0]
        assert item["liquidity"]["verdict"] == "NO_QUOTE" and item["blocked_by"] == ["LIQUIDITY_NO_QUOTE"]
        refused = client.post("/api/orchestrator/inbox/liq-1/approve",
                              json={"override_reason": "SIMULATED: must not override a missing quote"})
        assert refused.status_code == 409 and "Liquidity NO_QUOTE" in refused.json()["detail"]
        assert store.inbox.get("liq-1")["status"] == "PENDING_APPROVAL"
        fresh = datetime.now(timezone.utc).isoformat()
        state["chain"] = chain(ce=leg(volume=1_000), ts=fresh)
        thin = client.get("/api/orchestrator/inbox").json()["items"][0]
        assert thin["liquidity"]["verdict"] == "THIN" and thin["blocked_by"] == ["LIQUIDITY_THIN"]
        state["chain"] = chain(ts=fresh)
        good = client.get("/api/orchestrator/inbox").json()["items"][0]
        assert good["liquidity"]["verdict"] == "OK" and "blocked_by" not in good
        assert good["liquidity"]["volume_lots"] == 200


# ── T-526: stock underlyings have no Insight chain; the one contract is quoted instead ──────────────────────────
STOCK = {"label": "RELIANCE 27 OCT 1400 CE", "tradingsymbol": "RELIANCE26OCT1400CE", "option_type": "CE",
         "strike": 1400.0, "lot_size": 500, "expiry": "2026-10-27"}


def stock_quote(ts, bid=21.4, ask=21.6, ltp=21.5, volume=3_400_000, oi=1_250_000, source="KITE_LIVE"):
    """SIMULATED: the shape of Insight's GET /api/market/option-quote/{tradingsymbol} (insight_data chain.option_quote)."""
    return {"source": source, "provider": "KITE", "timestamp": ts, "tradingsymbol": "RELIANCE26OCT1400CE",
            "underlying": "RELIANCE", "strike": 1400.0, "option_type": "CE", "expiry": "2026-10-27", "lot_size": 500,
            "leg": {"strikePrice": 1400.0, "tradingsymbol": "RELIANCE26OCT1400CE", "bidprice": bid, "askPrice": ask,
                    "lastPrice": ltp, "totalTradedVolume": volume, "openInterest": oi}}


class RoutedClient(FakeClient):
    """The chain route answers 400 'Unknown symbol' for a stock (as Insight does today); the batched option-quotes route
    answers every symbol it has a quote for and lists the rest as invalid (as insight_data option_quotes does)."""
    def __init__(self, calls, quote, chain_body=None, quotes=None, status=200):
        super().__init__(calls, None)
        self.quote, self.chain_body, self.status = quote, chain_body, status
        self.quotes = quotes if quotes is not None else ({quote["tradingsymbol"]: quote} if quote else {})

    async def get(self, url):
        self.calls.append(url)
        if "/option-chain/" in url:
            if self.chain_body is not None:
                return type("R", (), {"status_code": 200, "json": lambda s: self.chain_body})()
            return type("R", (), {"status_code": 400, "json": lambda s: {"detail": "Unknown symbol RELIANCE"}})()
        if self.status != 200:
            return type("R", (), {"status_code": self.status, "json": lambda s: {"detail": "Kite is not logged in"}})()
        wanted = url.split("?ts=", 1)[1].split(",")
        body = {"source": "KITE_LIVE", "provider": "KITE",
                "quotes": {t: self.quotes[t] for t in wanted if t in self.quotes},
                "invalid": [{"tradingsymbol": t, "reason": f"{t} is not an option contract in the Kite NFO instrument list"}
                            for t in wanted if t not in self.quotes], "missing": []}
        return type("R", (), {"status_code": 200, "json": lambda s: body})()


def test_stock_option_is_judged_on_the_single_contract_quote():
    fresh = datetime.now(timezone.utc).isoformat()
    calls = []
    q = asyncio.run(liquidity.option_quote("RELIANCE", STOCK, LIMITS, lambda t: RoutedClient(calls, stock_quote(fresh))))
    assert calls == ["http://127.0.0.1:8004/api/market/option-chain/RELIANCE?expiry=2026-10-27",
                     "http://127.0.0.1:8004/api/market/option-quotes?ts=RELIANCE26OCT1400CE"]
    # 3,400,000 / 500 = 6,800 lots; 1,250,000 / 500 = 2,500 lots; spread 0.2 / 21.5 = 0.93 %
    assert q["verdict"] == "OK" and q["source"] == "KITE_LIVE" and q["as_of"] == fresh
    assert (q["bid"], q["ask"], q["ltp"], q["volume_lots"], q["oi_lots"], q["spread_pct"]) == \
        (21.4, 21.6, 21.5, 6800, 2500, 0.93)
    again = asyncio.run(liquidity.option_quote("RELIANCE", STOCK, LIMITS,
                                               lambda t: RoutedClient(calls, stock_quote(fresh, volume=20_000))))
    assert again["verdict"] == "OK" and len(calls) == 2              # TTL cache: no second read
    liquidity.CACHE.clear()
    thin = asyncio.run(liquidity.option_quote("RELIANCE", STOCK, LIMITS,
                                              lambda t: RoutedClient([], stock_quote(fresh, volume=20_000))))
    assert thin["verdict"] == "THIN" and thin["volume_lots"] == 40


def test_stock_quote_still_gets_every_check():
    q = asyncio.run(liquidity.option_quote("RELIANCE", STOCK, LIMITS,
                                           lambda t: RoutedClient([], stock_quote("2026-10-06T04:00:00+00:00"))))
    assert q["verdict"] == "NO_QUOTE" and "stale" in q["reasons"][0]
    liquidity.CACHE.clear()
    closed = asyncio.run(liquidity.option_quote("RELIANCE", STOCK, LIMITS, lambda t: RoutedClient(
        [], stock_quote(datetime.now(timezone.utc).isoformat(), source="KITE_CLOSED"))))
    assert closed["verdict"] == "NO_QUOTE" and "not a live feed" in closed["reasons"][0]


def test_no_single_contract_quote_is_no_quote_with_the_precise_reason():
    q = asyncio.run(liquidity.option_quote("RELIANCE", STOCK, LIMITS, lambda t: RoutedClient([], None)))
    assert q["verdict"] == "NO_QUOTE"
    assert q["reasons"] == ["Insight has no quote for RELIANCE26OCT1400CE: RELIANCE26OCT1400CE is not an option "
                            "contract in the Kite NFO instrument list"]
    liquidity.CACHE.clear()
    down = asyncio.run(liquidity.option_quote("RELIANCE", STOCK, LIMITS, lambda t: RoutedClient([], None, status=503)))
    assert down["reasons"] == ["Insight has no quote for RELIANCE26OCT1400CE: HTTP 503 (Kite is not logged in)"]


def test_forty_concurrent_contract_reads_are_one_batched_request():
    fresh = datetime.now(timezone.utc).isoformat()
    symbols = [f"STOCK{i}26OCT100CE" for i in range(40)]
    quotes = {t: {**stock_quote(fresh), "tradingsymbol": t} for t in symbols}
    calls = []
    factory = lambda timeout: RoutedClient(calls, None, quotes=quotes)

    async def run():
        return await asyncio.gather(*(liquidity.fetch_contract_quote(t, factory) for t in symbols + symbols[:5]))
    results = asyncio.run(run())
    assert len(calls) == 1 and calls[0].count(",") == 39             # one request, each symbol once
    assert all(body["tradingsymbol"] == t and reason is None for (body, reason), t in zip(results, symbols + symbols[:5]))
    asyncio.run(run())
    assert len(calls) == 1                                           # every symbol now served from the TTL cache


def test_prefetch_warms_every_card_in_one_request_then_cards_read_the_cache():
    fresh = datetime.now(timezone.utc).isoformat()
    calls = []
    factory = lambda timeout: RoutedClient(calls, stock_quote(fresh))
    asyncio.run(liquidity.prefetch_contract_quotes(["RELIANCE26OCT1400CE", "BOGUS26OCT1CE", None, "bad symbol"], factory))
    assert calls == ["http://127.0.0.1:8004/api/market/option-quotes?ts=RELIANCE26OCT1400CE,BOGUS26OCT1CE"]
    q = asyncio.run(liquidity.option_quote("RELIANCE", STOCK, LIMITS, factory))
    assert q["verdict"] == "OK" and [c for c in calls if "option-quotes" in c] == calls[:1]


def test_stock_quote_passes_quote_vs_levels_inside_the_card_levels():
    from orchestrator.ideas import risk_gate
    fresh = datetime.now(timezone.utc)
    q = asyncio.run(liquidity.option_quote("RELIANCE", STOCK, LIMITS,
                                           lambda t: RoutedClient([], stock_quote(fresh.isoformat()))))
    context = {"quote_required": True, "now": fresh, "approval_quote": {"max_entry_drift_percent": 10},
               "quote": {"bid": q["bid"], "ask": q["ask"], "ltp": q["ltp"], "volume": q["volume_lots"],
                         "oi": q["oi_lots"], "as_of": q["as_of"]}}
    subject = {"event_type": "IDEA", "entry": 21.0, "stop": 17.0, "targets": [24.0, 27.0]}
    check = risk_gate._quote_vs_levels(subject, context, {}, {})
    assert check["status"] == "PASS", check
    assert risk_gate._quote_vs_levels(subject, {**context, "quote": None}, {}, {})["status"] == "UNAVAILABLE"


def test_index_contract_in_the_chain_does_not_read_the_single_quote():
    calls = []
    body = chain(ts=datetime.now(timezone.utc).isoformat())
    q = asyncio.run(liquidity.option_quote("X", CONTRACT, LIMITS, lambda t: RoutedClient(calls, None, chain_body=body)))
    assert q["verdict"] == "OK" and len(calls) == 1 and "/option-chain/X" in calls[0]
