"""T-278 / T-318 (R-092): live liquidity quote at approval, from the Insight chain (cached, single in-flight)."""
import asyncio
from datetime import datetime, timezone
from urllib.parse import parse_qs, urlsplit

import pytest
from fastapi.testclient import TestClient

from ideas import clock as clk
from ideas.api import create_app
from ideas.ideas import liquidity, ws_quotes
from ideas.ideas import quote_rules
from ideas.ideas.store import IdeaStore
from ideas.tests.test_runtime import make_settings
from shared.observability.service_token import service_headers

LIMITS = {"max_bid_ask_spread_percent": 2.0, "min_option_volume": 100, "min_option_oi": 500}
NOW = datetime(2026, 10, 6, 5, 0, tzinfo=timezone.utc)
CONTRACT = {"label": "X 27 OCT 100 CE", "tradingsymbol": "X26OCT100CE", "option_type": "CE", "lot_size": 1000,
            "expiry_display": "27 Oct 2026"}


def leg(bid=9.9, ask=10.0, volume=200_000, oi=900_000, symbol="X26OCT100CE"):
    return {"tradingsymbol": symbol, "bidprice": bid, "askPrice": ask, "lastPrice": 10.0,
            "totalTradedVolume": volume, "openInterest": oi}


def chain(ce=None, source="KITE_LIVE", ts="2026-10-06T04:59:30+00:00", lot=None):
    """T-3490: the leg carries its own Kite quote stamp (market_data.options.option_side), ``ts`` unless it has one."""
    ce = ce if ce is not None else leg()
    return {"symbol": "X", "source": source, "timestamp": ts, "lot_size": lot,
            "strikes": [{"strikePrice": 100.0, "CE": {"timestamp": ts, **ce} if ce else ce, "PE": {}}]}


def test_t3490_the_age_is_the_contracts_own_leg_stamp_never_the_chains_newest():
    """T-3490: the chain's stamp is the newest of all its legs (market_data/chain.py max()); a far strike quoted 300 s
    ago inside a chain stamped 2 s ago is stale, and a leg with no stamp of its own is never fresh."""
    from datetime import timedelta
    fresh, old = (NOW - timedelta(seconds=2)).isoformat(), (NOW - timedelta(seconds=300)).isoformat()
    stale = liquidity.build_quote(chain(ce={**leg(), "timestamp": old}, ts=fresh), CONTRACT, LIMITS, NOW)
    assert stale["verdict"] == "NO_QUOTE" and "own quote is stale (300s old)" in stale["reasons"][0]
    unstamped = {"symbol": "X", "source": "KITE_LIVE", "timestamp": fresh, "lot_size": None,
                 "strikes": [{"strikePrice": 100.0, "CE": leg(), "PE": {}}]}
    blank = liquidity.build_quote(unstamped, CONTRACT, LIMITS, NOW)
    assert blank["verdict"] == "NO_QUOTE" and "no valid timestamp" in blank["reasons"][0]
    ok = liquidity.build_quote(chain(ce={**leg(), "timestamp": fresh}, ts=fresh), CONTRACT, LIMITS, NOW)
    assert ok["verdict"] == "OK" and ok["as_of"] == datetime.fromisoformat(fresh).isoformat()
    # a single-contract quote (no chain): its own stamp is the contract's, so it is judged as before
    one = liquidity.chain_from_contract_quote({"source": "KITE_LIVE", "timestamp": fresh, "strike": 100.0,
                                               "option_type": "CE", "lot_size": 1000, "leg": leg()}, "X")
    assert liquidity.build_quote(one, CONTRACT, LIMITS, NOW)["verdict"] == "OK"


def test_t3535_a_future_stamped_contract_quote_is_no_quote_like_the_gate():
    """T-3535: risk_gate._quote and option_lane.check refuse a quote stamped more than 5 s ahead (I-008); the
    liquidity check must too, or a clock-skewed leg reads as a fresh OK quote."""
    from datetime import timedelta
    ahead = (NOW + timedelta(seconds=30)).isoformat()
    q = liquidity.build_quote(chain(ce={**leg(), "timestamp": ahead}, ts=ahead), CONTRACT, LIMITS, NOW)
    assert q["verdict"] == "NO_QUOTE" and "stamped 30s in the future" in q["reasons"][0]
    assert quote_rules.block_reason(q).startswith("Liquidity NO_QUOTE")
    # inside the 5 s tolerance the quote is still judged (a small skew is not a refusal)
    near = (NOW + timedelta(seconds=3)).isoformat()
    skewed = liquidity.build_quote(chain(ce={**leg(), "timestamp": near}, ts=near), CONTRACT, LIMITS, NOW)
    assert skewed["verdict"] == "OK"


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
    assert quote_rules.block_reason(q).startswith("Liquidity THIN: spread 10.53% above maximum 2%")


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
    assert q["verdict"] == "NO_QUOTE" and q["reasons"] and quote_rules.block_reason(q).startswith("Liquidity NO_QUOTE")


def test_chain_lot_size_is_used_when_the_contract_has_none():
    q = liquidity.build_quote(chain(lot=1000), {**CONTRACT, "lot_size": None}, LIMITS, NOW)
    assert q["verdict"] == "OK" and q["lot_size"] == 1000


def test_ok_quote_has_no_block_reason():
    assert quote_rules.block_reason(liquidity.build_quote(chain(), CONTRACT, LIMITS, NOW)) is None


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
    monkeypatch.setenv("INSIGHT_DATA_BASE_URL", "http://127.0.0.1:8004")
    monkeypatch.setenv("IDEAS_QUOTE_TTL_SECONDS", "10")
    monkeypatch.delenv("SIGNAL_ENGINE_URL", raising=False)
    # T-808: no test reaches a real signal engine; the WebSocket quote tests below pass their own fake client.
    # T-1316: the real signature (timeout / quiet), as the no-wait read passes them
    monkeypatch.setattr(ws_quotes, "fetch", lambda contracts, factory=None, timeout=1.5, quiet=False:
                        _ws_fetch(contracts, factory or _no_engine))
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
    # one chain read, cached for the TTL; the per-card single-contract path never calls Insight (T-526 re-land)
    assert q["verdict"] == "NO_QUOTE" and len(calls) == 1
    assert q["reasons"] == ["Insight has no quote for X26OCT100CE: no live quote was fetched for this contract in "
                            "this read"]


def test_expiry_is_taken_from_the_contract_display_date():
    assert liquidity._expiry_iso({"expiry_display": "27 Oct 2026"}) == "2026-10-27"
    assert liquidity._expiry_iso({"expiry": "2026-10-27"}) == "2026-10-27"
    assert liquidity._expiry_iso({}) is None


def test_card_liquidity_without_a_quote_thin_and_ok(tmp_path, monkeypatch):
    from ideas.tests.test_t1775_essential_unavailable import essentials_verified
    essentials_verified(monkeypatch)   # T-1775: this test isolates the liquidity rule; the essentials are verified
    from ideas.ideas import monitor
    from shared.session import IST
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
        item = client.get("/api/ideas/inbox").json()["items"][0]
        assert item["liquidity"]["verdict"] == "NO_QUOTE" and item["blocked_by"] == ["LIQUIDITY_NO_QUOTE"]
        fresh = datetime.now(timezone.utc).isoformat()
        state["chain"] = chain(ce=leg(volume=1_000), ts=fresh)
        from ideas.ideas.router import shared as router_shared
        monkeypatch.setattr(router_shared, "kept_clock", lambda: float("inf"))   # past the kept-list window
        # the case file's fresh read takes its own quote (the retired approve route did before 5 Nov)
        thin = client.get("/api/ideas/inbox/liq-1", params={"fresh": "true"}).json()["item"]
        # owner 22 Oct 2026 (docs/DECISIONS.md): THIN is approvable with a written reason, never REFUSED; it keeps
        # its hard-to-exit line. Old code: blocked_by LIQUIDITY_THIN, approval REFUSED, every approve 409.
        assert thin["liquidity"]["verdict"] == "THIN" and "blocked_by" not in thin
        assert thin["hard_to_exit"]["line"].startswith("hard to exit: volume ")
        assert thin["approval"]["state"] == "OVERRIDE", thin["approval"]
        assert any(r.startswith("Liquidity THIN: ") for r in thin["approval"]["override"])
        state["chain"] = chain(ts=fresh)
        good = client.get("/api/ideas/inbox/liq-1", params={"fresh": "true"}).json()["item"]
        assert good["liquidity"]["verdict"] == "OK" and "blocked_by" not in good and "hard_to_exit" not in good
        assert good["liquidity"]["volume_lots"] == 200


# ── T-526: stock underlyings have no Insight chain; the one contract is quoted instead ──────────────────────────
# Re-land rules (5740fbb reverted the first deploy, which overloaded market_data): ONE option-quotes request per read
# cycle (prefetch_contract_quotes), the per-card path only reads that cache, timeout <= 3 s, backoff after a failure,
# answers (also missing / invalid contracts) cached for the TTL, concurrent readers share one flight.
STOCK = {"label": "RELIANCE 27 OCT 1400 CE", "tradingsymbol": "RELIANCE26OCT1400CE", "option_type": "CE",
         "strike": 1400.0, "lot_size": 500, "expiry": "2026-10-27"}


def stock_quote(ts, bid=21.4, ask=21.6, ltp=21.5, volume=3_400_000, oi=1_250_000, source="KITE_LIVE",
                tradingsymbol="RELIANCE26OCT1400CE"):
    """SIMULATED: the shape of one body of Insight's GET /api/market/option-quotes (market_data chain.option_quotes)."""
    return {"source": source, "provider": "KITE", "timestamp": ts, "tradingsymbol": tradingsymbol,
            "underlying": "RELIANCE", "strike": 1400.0, "option_type": "CE", "expiry": "2026-10-27", "lot_size": 500,
            "leg": {"strikePrice": 1400.0, "tradingsymbol": tradingsymbol, "bidprice": bid, "askPrice": ask,
                    "lastPrice": ltp, "totalTradedVolume": volume, "openInterest": oi}}


class RoutedClient(FakeClient):
    """The chain route answers 400 'Unknown symbol' for a stock (as Insight does); the batched option-quotes route
    answers every symbol it has a quote for, lists `missing` / `pending` ones, and the rest as invalid."""
    def __init__(self, calls, quote, chain_body=None, quotes=None, status=200, missing=(), pending=(), delay=0.0,
                 timeouts=None, served=None):
        super().__init__(calls, None, delay=delay)
        self.quote, self.chain_body, self.status, self.served = quote, chain_body, status, served
        self.quotes = quotes if quotes is not None else ({quote["tradingsymbol"]: quote} if quote else {})
        self.missing, self.pending, self.timeouts = set(missing), set(pending), timeouts

    async def get(self, url):
        self.calls.append(url)
        if url.endswith("/option-chain-symbols"):   # T-1566: market-data's served list (404 = an older build)
            if self.served is None:
                return type("R", (), {"status_code": 404, "json": lambda s: {"detail": "Not Found"}})()
            return type("R", (), {"status_code": 200, "json": lambda s: {"symbols": list(self.served)}})()
        if "/option-chain/" in url:
            if self.chain_body is not None:
                return type("R", (), {"status_code": 200, "json": lambda s: self.chain_body})()
            return type("R", (), {"status_code": 400, "json": lambda s: {"detail": "Unknown symbol RELIANCE"}})()
        await asyncio.sleep(self.delay)
        if self.status != 200:
            return type("R", (), {"status_code": self.status, "json": lambda s: {"detail": "Kite is not logged in"}})()
        wanted = parse_qs(urlsplit(url).query).get("ts", [""])[0].split(",")   # parsed as a real server would
        known = set(self.quotes) | self.missing | self.pending
        body = {"source": "KITE_LIVE", "provider": "KITE",
                "quotes": {t: self.quotes[t] for t in wanted if t in self.quotes},
                "invalid": [{"tradingsymbol": t, "reason": f"{t} is not an option contract in the Kite NFO instrument list"}
                            for t in wanted if t not in known],
                "missing": [t for t in wanted if t in self.missing], "pending": [t for t in wanted if t in self.pending]}
        return type("R", (), {"status_code": 200, "json": lambda s: body})()


def routed(calls, *args, **kwargs):
    timeouts = kwargs.pop("timeouts", None)

    def factory(timeout):
        if timeouts is not None:
            timeouts.append(timeout)
        return RoutedClient(calls, *args, **kwargs)
    return factory


def quoted(contract, factory, symbol="RELIANCE"):
    """One read cycle as the inbox runs it: the batched prefetch, then the card's quote."""
    async def run():
        await liquidity.prefetch_contract_quotes([contract["tradingsymbol"]], factory)
        return await liquidity.option_quote(symbol, contract, LIMITS, factory)
    return asyncio.run(run())


def option_quote_calls(calls):
    return [c for c in calls if "/option-quotes" in c]


def test_stock_option_is_judged_on_the_single_contract_quote():
    fresh = datetime.now(timezone.utc).isoformat()
    calls = []
    q = quoted(STOCK, routed(calls, stock_quote(fresh)))
    assert calls == ["http://127.0.0.1:8004/api/market/option-quotes?ts=RELIANCE26OCT1400CE",
                     "http://127.0.0.1:8004/api/market/option-chain/RELIANCE?expiry=2026-10-27"]
    # 3,400,000 / 500 = 6,800 lots; 1,250,000 / 500 = 2,500 lots; spread 0.2 / 21.5 = 0.93 %
    assert q["verdict"] == "OK" and q["source"] == "KITE_LIVE" and q["as_of"] == fresh
    assert (q["bid"], q["ask"], q["ltp"], q["volume_lots"], q["oi_lots"], q["spread_pct"]) == \
        (21.4, 21.6, 21.5, 6800, 2500, 0.93)
    again = quoted(STOCK, routed(calls, stock_quote(fresh, volume=20_000)))
    assert again["verdict"] == "OK" and len(calls) == 2              # TTL cache: no second read of either route
    liquidity.CACHE.clear()
    thin = quoted(STOCK, routed([], stock_quote(fresh, volume=20_000)))
    assert thin["verdict"] == "THIN" and thin["volume_lots"] == 40


def test_stock_quote_still_gets_every_check():
    q = quoted(STOCK, routed([], stock_quote("2026-10-06T04:00:00+00:00")))
    assert q["verdict"] == "NO_QUOTE" and "stale" in q["reasons"][0]
    liquidity.CACHE.clear()
    closed = quoted(STOCK, routed([], stock_quote(datetime.now(timezone.utc).isoformat(), source="KITE_CLOSED")))
    assert closed["verdict"] == "NO_QUOTE" and "not a live feed" in closed["reasons"][0]


def test_no_single_contract_quote_is_no_quote_with_the_precise_reason():
    q = quoted(STOCK, routed([], None))
    assert q["verdict"] == "NO_QUOTE"
    assert q["reasons"] == ["Insight has no quote for RELIANCE26OCT1400CE: RELIANCE26OCT1400CE is not an option "
                            "contract in the Kite NFO instrument list"]
    liquidity.CACHE.clear()
    down = quoted(STOCK, routed([], None, status=503))
    assert down["verdict"] == "NO_QUOTE" and down["reasons"][0].startswith(
        "Insight has no quote for RELIANCE26OCT1400CE: Insight option-quotes paused for 30s after a failed read "
        "(HTTP 503 (Kite is not logged in))")


def test_the_card_path_never_calls_insight_a_miss_is_no_quote():
    calls = []
    q = asyncio.run(liquidity.option_quote("RELIANCE", STOCK, LIMITS, routed(calls, stock_quote(
        datetime.now(timezone.utc).isoformat()))))
    assert option_quote_calls(calls) == []                           # no prefetch -> no per-card network call
    assert q["verdict"] == "NO_QUOTE" and "no live quote was fetched" in q["reasons"][0]


def test_forty_five_pending_stock_ideas_cost_one_batch_request_per_inbox_read(tmp_path, monkeypatch):
    """The reverted deploy sent ~50 one-symbol batches per inbox read; now one request covers every card."""
    from ideas.ideas import monitor
    from shared.session import IST
    monkeypatch.setattr(monitor, "clock", lambda: datetime(2026, 10, 5, 10, 35, tzinfo=IST))
    settings = make_settings(tmp_path / "orchestrator.sqlite3", insight=False)
    store = IdeaStore(settings.database_path, "LIVE")
    store.initialize()
    symbols = [f"STOCK{i}26OCT100CE" for i in range(45)]
    for i, ts in enumerate(symbols):
        contract = {**STOCK, "label": f"STOCK{i} 27 OCT 100 CE", "tradingsymbol": ts, "strike": 100.0}
        store.inbox.accept(event_id=f"liq45-{i}", source="IDEAS", category="OPTION_IDEA", title=f"NEW IDEA · STOCK{i}",
                           message="SIMULATED test idea", symbol=f"STOCK{i}", event_at="2026-10-05T10:30:00+05:30",
                           payload={"idea_id": f"i-45-{i}", "kind": "OPTION", "event_type": "IDEA", "price": 21.5,
                                    "contract": contract, "detail": {"stop": 18.0, "targets": [23.0, 24.0, 25.0]}})

    async def no_chain(symbol, expiry, client_factory=None):   # stocks: Insight has no chain
        return None
    monkeypatch.setattr(liquidity, "fetch_chain", no_chain)
    fresh = datetime.now(timezone.utc).isoformat()
    quotes = {ts: {**stock_quote(fresh, tradingsymbol=ts), "strike": 100.0,
                   "leg": {**stock_quote(fresh, tradingsymbol=ts)["leg"], "strikePrice": 100.0}} for ts in symbols}
    calls = []
    # the DEFAULT client (no factory passed by the read path); T-1349: built by liquidity._client
    monkeypatch.setattr(liquidity, "_client", lambda timeout: RoutedClient(calls, None, quotes=quotes))
    import itertools
    from ideas.ideas.router import shared as router_shared
    monkeypatch.setattr(router_shared, "kept_clock", itertools.count(0, 10 ** 6).__next__)   # every read builds
    with TestClient(create_app(settings)) as client:
        def landed():   # T-1316: the GET does not wait for the batch; the test waits for it on the app's own loop
            async def wait():
                for flight in [f.task for f in liquidity._running_flights()]:   # T-1967: the batches in flight
                    await asyncio.wait_for(asyncio.shield(flight), 5)
            client.portal.call(wait)

        items = client.get("/api/ideas/inbox", params={"limit": 100}).json()["items"]
        # T-1316: a cold read answers without waiting; a card whose quote has not landed yet is not OK (fail closed)
        assert len(items) == 45
        landed()
        assert len(calls) == 1                                       # ONE request for 45 cards
        assert sorted(calls[0].split("?ts=", 1)[1].split("&", 1)[0].split(",")) == sorted(symbols)
        items = client.get("/api/ideas/inbox", params={"limit": 100}).json()["items"]
        assert all(item["liquidity"]["verdict"] == "OK" for item in items), items[0]["liquidity"]
        assert len(calls) == 1                                       # the next read within the TTL: no request
        # the TTL runs out between reads: each read starts ONE background batch, never one request per card (the
        # reverted code sent one 1-symbol batch per card), and the cards read the cached answers meanwhile
        monkeypatch.setenv("IDEAS_QUOTE_TTL_SECONDS", "0")
        for n in (2, 3):
            items = client.get("/api/ideas/inbox", params={"limit": 100}).json()["items"]
            landed()
            assert len(calls) == n and all(item["liquidity"]["verdict"] == "OK" for item in items)


def test_a_timeout_backs_off_no_request_until_it_ends(monkeypatch):
    import httpx
    monkeypatch.setenv("IDEAS_QUOTE_TIMEOUT_SECONDS", "30")         # a long configured timeout is capped at 3 s

    class TimeoutClient(FakeClient):
        async def get(self, url):
            self.calls.append(url)
            raise httpx.ReadTimeout("SIMULATED: Insight queued behind the Kite quote limiter")
    calls, timeouts = [], []

    def factory(timeout):
        timeouts.append(timeout)
        return TimeoutClient(calls, None)

    async def cycles(n):
        out = []
        for _ in range(n):
            await liquidity.prefetch_contract_quotes([STOCK["tradingsymbol"]], factory)
            out.append(await liquidity.fetch_contract_quote(STOCK["tradingsymbol"]))
        return out
    results = asyncio.run(cycles(5))
    assert len(calls) == 1 and timeouts == [3.0]                     # one request, then nothing during the backoff
    assert all(quote is None and "paused for 30s" in reason and "ReadTimeout" in reason for quote, reason in results)
    liquidity._QSTATE["backoff_until"] = 0.0                          # the backoff has ended
    asyncio.run(cycles(1))
    assert len(calls) == 2


def test_missing_and_invalid_contracts_are_cached_pending_ones_are_asked_again():
    fresh = datetime.now(timezone.utc).isoformat()
    calls = []
    factory = routed(calls, None, quotes={"A26OCT1CE": stock_quote(fresh, tradingsymbol="A26OCT1CE")},
                     missing={"B26OCT1CE"}, pending={"C26OCT1CE"})

    async def cycle():
        await liquidity.prefetch_contract_quotes(["A26OCT1CE", "B26OCT1CE", "C26OCT1CE", "D26OCT1CE"], factory)
        return {t: await liquidity.fetch_contract_quote(t) for t in ("A26OCT1CE", "B26OCT1CE", "C26OCT1CE", "D26OCT1CE")}
    first = asyncio.run(cycle())
    assert first["A26OCT1CE"][0]["tradingsymbol"] == "A26OCT1CE"
    assert first["B26OCT1CE"] == (None, "Kite returned no quote for this contract")
    assert first["C26OCT1CE"][0] is None and "still fetching" in first["C26OCT1CE"][1]
    assert first["D26OCT1CE"][0] is None and "not an option contract" in first["D26OCT1CE"][1]
    asyncio.run(cycle())
    # the next read asks only for the pending contract; quoted, missing and invalid ones come from the TTL cache
    assert calls[1:] == ["http://127.0.0.1:8004/api/market/option-quotes?ts=C26OCT1CE"]


def test_symbols_with_an_ampersand_do_not_cut_the_batch_short():
    """T-789 (live 15 Oct 10:00): GVT&D / M&M sent raw in ?ts= split the query at '&', so every later contract read
    'Kite returned no quote' and the whole Desk was BLOCKED."""
    fresh = datetime.now(timezone.utc).isoformat()
    symbols = ["ABB26OCT6800PE", "GVT&D26OCT4000PE", "M&M26OCT3000CE", "ATHERENERG26OCT1440PE"]
    calls = []
    factory = routed(calls, None, quotes={t: stock_quote(fresh, tradingsymbol=t) for t in symbols})

    async def cycle():
        await liquidity.prefetch_contract_quotes(symbols, factory)
        return {t: await liquidity.fetch_contract_quote(t) for t in symbols}
    got = asyncio.run(cycle())
    assert len(calls) == 1 and "%26" in calls[0]
    assert {t: (q or {}).get("tradingsymbol") for t, (q, _why) in got.items()} == {t: t for t in symbols}


def test_concurrent_reads_share_one_fetch():
    fresh = datetime.now(timezone.utc).isoformat()
    symbols = [f"STOCK{i}26OCT100CE" for i in range(40)]
    quotes = {t: stock_quote(fresh, tradingsymbol=t) for t in symbols}
    calls = []
    factory = routed(calls, None, quotes=quotes, delay=0.05)

    async def run():
        await asyncio.gather(*(liquidity.prefetch_contract_quotes(symbols, factory) for _ in range(5)))
        return [await liquidity.fetch_contract_quote(t) for t in symbols]
    results = asyncio.run(run())
    assert len(calls) == 1 and calls[0].count(",") == 39             # one request, each symbol once
    assert all(body["tradingsymbol"] == t and reason is None for (body, reason), t in zip(results, symbols))
    asyncio.run(run())
    assert len(calls) == 1                                           # every symbol now served from the TTL cache


def test_one_request_is_capped_at_the_batch_limit():
    calls = []
    symbols = [f"S{i}26OCT1CE" for i in range(130)]
    asyncio.run(liquidity.prefetch_contract_quotes(symbols + [None, "bad symbol"], routed(calls, None)))
    assert len(calls) == 1 and calls[0].split("?ts=", 1)[1].split(",") == symbols[:liquidity.MAX_BATCH]


def test_stock_quote_passes_quote_vs_levels_inside_the_card_levels():
    from ideas.ideas import risk_gate
    fresh = datetime.now(timezone.utc)
    q = quoted(STOCK, routed([], stock_quote(fresh.isoformat())))
    context = {"quote_required": True, "now": fresh, "approval_quote": {"max_entry_drift_percent": 10, "max_quote_age_seconds": 60},
               "quote": {"bid": q["bid"], "ask": q["ask"], "ltp": q["ltp"], "volume": q["volume_lots"],
                         "oi": q["oi_lots"], "as_of": q["as_of"]}}
    subject = {"event_type": "IDEA", "entry": 21.0, "stop": 17.0, "targets": [24.0, 27.0]}
    check = risk_gate._quote_vs_levels(subject, context, {}, {})
    assert check["status"] == "PASS", check
    assert risk_gate._quote_vs_levels(subject, {**context, "quote": None}, {}, {})["status"] == "UNAVAILABLE"


def test_index_contract_in_the_chain_does_not_read_the_single_quote():
    calls = []
    body = chain(ts=datetime.now(timezone.utc).isoformat())
    q = asyncio.run(liquidity.option_quote("X", CONTRACT, LIMITS, routed(calls, None, chain_body=body)))
    assert q["verdict"] == "OK" and len(calls) == 1 and "/option-chain/X" in calls[0]



# --- DF-4 / T-808 phase 2: idea contracts from the engine's WebSocket (tier C) first, Insight REST for the rest ---
_ws_fetch = ws_quotes.fetch


class _no_engine:   # noqa: N801 - a client factory that refuses, like an engine that is not running
    def __init__(self, timeout):
        pass

    async def __aenter__(self):
        raise ConnectionRefusedError("no signal engine in tests")

    async def __aexit__(self, *a):
        return False


class EngineClient:
    """SIMULATED signal engine /ticks/latest: answers the watch ticks it has for the requested tokens."""
    def __init__(self, calls, ticks):
        self.calls, self.ticks = calls, ticks

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    async def post(self, url, params=None, headers=None):
        assert headers == service_headers() != {}                     # T-2528: the lease read carries the token
        self.calls.append((url, dict(params or {})))
        wanted = (params or {}).get("tokens", "").split(",")
        body = {"ws": {"state": "connected", "connected": True},
                "ticks": {t: self.ticks[t] for t in wanted if t in self.ticks}, "refused": []}
        return type("R", (), {"status_code": 200, "json": lambda s: body})()


def engine(calls, ticks):
    return lambda timeout: EngineClient(calls, ticks)


def ws_tick(ts, bid=21.4, ask=21.6, ltp=21.5, volume=3_400_000, oi=1_250_000, age=0.4):
    return {"ltp": ltp, "bid": bid, "ask": ask, "volume": volume, "oi": oi, "exchange_ts": ts, "recv_ts": ts,
            "recv_epoch": 0.0, "age_s": age}


def test_to_quote_needs_a_complete_fresh_book():
    fresh = "2026-10-15T05:00:00+00:00"
    q = ws_quotes.to_quote("RELIANCE26OCT1400CE", STOCK, ws_tick(fresh), max_age=10)
    assert q["source"] == "KITE_WS_LIVE" and q["timestamp"] == fresh and q["lot_size"] == 500
    assert q["leg"] == {"tradingsymbol": "RELIANCE26OCT1400CE", "bidprice": 21.4, "askPrice": 21.6, "lastPrice": 21.5,
                        "totalTradedVolume": 3_400_000, "openInterest": 1_250_000}
    for key in ("bid", "ask", "volume", "oi", "exchange_ts"):          # an ltp-only packet is not a quote
        tick = ws_tick(fresh)
        tick.pop(key)
        assert ws_quotes.to_quote("RELIANCE26OCT1400CE", STOCK, tick, max_age=10) is None, key
    assert ws_quotes.to_quote("RELIANCE26OCT1400CE", STOCK, ws_tick(fresh, age=10.5), max_age=10) is None
    assert ws_quotes.to_quote("RELIANCE26OCT1400CE", STOCK, None, max_age=10) is None
    # T-3514: the tick's best-level quantities reach the leg (the options lane's depth check); never invented
    deep = ws_quotes.to_quote("RELIANCE26OCT1400CE", STOCK, {**ws_tick(fresh), "bid_qty": 1500, "ask_qty": 0},
                              max_age=10)
    assert deep["leg"]["bidQty"] == 1500 and "askQty" not in deep["leg"]


def test_websocket_book_answers_and_only_the_rest_goes_to_insight(monkeypatch):
    fresh = datetime.now(timezone.utc).isoformat()
    monkeypatch.setattr(ws_quotes, "fetch", _ws_fetch)
    ws = {**STOCK, "instrument_token": 9101}
    no_token = {**STOCK, "tradingsymbol": "SBIN26OCT800CE", "strike": 800.0}
    warming = {**STOCK, "tradingsymbol": "TCS26OCT3000CE", "strike": 3000.0, "instrument_token": 9103}
    engine_calls, calls = [], []
    rest = routed(calls, None, quotes={s: stock_quote(fresh, tradingsymbol=s) for s in ("SBIN26OCT800CE", "TCS26OCT3000CE")})

    async def run():
        await liquidity.prefetch_contract_quotes([ws, no_token, warming], rest, ws_factory=engine(engine_calls, {"9101": ws_tick(fresh)}))
        return await liquidity.option_quote("RELIANCE", ws, LIMITS, rest)
    q = asyncio.run(run())
    assert engine_calls == [("http://127.0.0.1:8005/ticks/latest", {"tokens": "9101,9103", "tier": "C"})]
    assert option_quote_calls(calls) == ["http://127.0.0.1:8004/api/market/option-quotes?ts=SBIN26OCT800CE,TCS26OCT3000CE"]
    assert q["verdict"] == "OK" and q["source"] == "KITE_WS_LIVE" and q["as_of"] == fresh
    assert (q["bid"], q["ask"], q["volume_lots"], q["oi_lots"], q["spread_pct"]) == (21.4, 21.6, 6800, 2500, 0.93)


def test_a_thin_websocket_book_is_judged_by_the_same_limits(monkeypatch):
    fresh = datetime.now(timezone.utc).isoformat()
    monkeypatch.setattr(ws_quotes, "fetch", _ws_fetch)
    ws = {**STOCK, "instrument_token": 9101}

    async def run():
        await liquidity.prefetch_contract_quotes([ws], routed([], None), ws_factory=engine([], {"9101": ws_tick(fresh, bid=20.0, ask=23.0)}))
        return await liquidity.option_quote("RELIANCE", ws, LIMITS, routed([], None))
    q = asyncio.run(run())
    assert q["verdict"] == "THIN" and q["source"] == "KITE_WS_LIVE" and any("spread" in r for r in q["reasons"])


def test_engine_down_falls_back_to_insight_unchanged(monkeypatch):
    fresh = datetime.now(timezone.utc).isoformat()
    monkeypatch.setattr(ws_quotes, "fetch", _ws_fetch)
    calls = []
    q = asyncio.run(_prefetch_then_quote({**STOCK, "instrument_token": 9101}, routed(calls, stock_quote(fresh)), _no_engine))
    assert q["verdict"] == "OK" and q["source"] == "KITE_LIVE" and len(option_quote_calls(calls)) == 1


class _HealthClient:
    def __init__(self, body, status=200):
        self.body, self.status = body, status

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    async def get(self, url):
        assert url.endswith("/health")
        return type("R", (), {"status_code": self.status, "json": lambda s: self.body})()


def test_t826_quote_feed_state_names_the_shared_cause():
    early = {"in_flush_window": True, "detail": "Kite login saved at 06:12 IST, before 07:35"}
    expired = asyncio.run(liquidity.quote_feed_state(lambda t: _HealthClient({"kite_token_state": "EXPIRED", "kite_login_timing": early})))
    assert expired["state"] == "UNAVAILABLE" and "after 07:35" in expired["detail"] and "06:12" in expired["detail"]
    liquidity.CACHE.clear()
    ok = asyncio.run(liquidity.quote_feed_state(lambda t: _HealthClient({"kite_token_state": "VALID"})))
    assert ok["state"] == "OK"
    liquidity.CACHE.clear()
    down = asyncio.run(liquidity.quote_feed_state(lambda t: _HealthClient(None, 503)))
    assert down["state"] == "UNKNOWN"
    # cached for QUOTE_FEED_TTL_SECONDS: a second read does not call Insight again
    calls = []
    liquidity.CACHE.clear()

    def counting(t):
        calls.append(1)
        return _HealthClient({"kite_token_state": "VALID"})
    asyncio.run(liquidity.quote_feed_state(counting))
    asyncio.run(liquidity.quote_feed_state(counting))
    assert len(calls) == 1


async def _prefetch_then_quote(contract, rest, ws_factory):
    await liquidity.prefetch_contract_quotes([contract], rest, ws_factory=ws_factory)
    return await liquidity.option_quote("RELIANCE", contract, LIMITS, rest)


# --- T-1289 (live 22 Oct 09:53): WIPRO26NOV192.5CE is listed by Kite (half-rupee strike) but no read ever quoted it ---
WIPRO = {"label": "WIPRO NOV 192.5 CE", "tradingsymbol": "WIPRO26NOV192.5CE", "option_type": "CE", "strike": 192.5,
         "lot_size": 500, "expiry": "2026-11-23", "instrument_token": 9201}


def test_t1289_a_listed_fractional_strike_is_quoted_not_dropped():
    """The old tradingsymbol rule had no '.', so the contract was dropped from the batch (and refused by market_data):
    the card was NO_QUOTE for good. SIMULATED quote in Insight's option-quotes shape."""
    liquidity.reset_quote_state()
    fresh = datetime.now(timezone.utc).isoformat()
    body = {**stock_quote(fresh, tradingsymbol=WIPRO["tradingsymbol"]), "strike": 192.5}
    body["leg"] = {**body["leg"], "strikePrice": 192.5}
    calls = []
    q = quoted(WIPRO, routed(calls, body), symbol="WIPRO")
    assert option_quote_calls(calls) == ["http://127.0.0.1:8004/api/market/option-quotes?ts=WIPRO26NOV192.5CE"]
    assert q["verdict"] == "OK" and q["source"] == "KITE_LIVE", q["reasons"]


def test_t1289_an_unreadable_tradingsymbol_says_so_plainly():
    q = asyncio.run(liquidity.option_quote("WIPRO", {**WIPRO, "tradingsymbol": "WIPRO 192,5 CE"}, LIMITS))
    assert q["verdict"] == "NO_QUOTE"
    assert q["reasons"] == ["WIPRO 192,5 CE is not a Kite option tradingsymbol, so it cannot be quoted"]


# --- T-1290 (live 22 Oct 09:58): a WebSocket read timeout flipped option cards to LIQUIDITY_NO_QUOTE ---
class _ws_timeout:   # noqa: N801 - the engine accepts the request and does not answer in time
    def __init__(self, timeout):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    async def post(self, url, params=None, headers=None):
        import httpx
        raise httpx.ReadTimeout("SIMULATED: engine busy")


def warming_insight(calls, quote):
    """SIMULATED Insight: a contract it was never asked for is `pending` on the first request (its Kite fetch outlasts
    OPTION_QUOTE_WAIT), quoted on the next one (that request waits on the fetch already running)."""
    asked = []

    def factory(timeout):
        first = not asked
        asked.append(1)
        return RoutedClient(calls, None, quotes={} if first else {quote["tradingsymbol"]: quote},
                            pending={quote["tradingsymbol"]} if first else ())
    return factory


def test_t1290_a_websocket_timeout_still_yields_the_insight_quote_in_the_same_read(monkeypatch):
    monkeypatch.setattr(ws_quotes, "fetch", _ws_fetch)
    liquidity.reset_quote_state()
    fresh = datetime.now(timezone.utc).isoformat()
    contract = {**STOCK, "instrument_token": 9101}
    calls = []
    q = asyncio.run(_prefetch_then_quote(contract, warming_insight(calls, stock_quote(fresh)), _ws_timeout))
    assert q["verdict"] == "OK" and q["source"] == "KITE_LIVE", q["reasons"]   # old code: NO_QUOTE 'still fetching'
    assert len(option_quote_calls(calls)) == 2                                 # the batch, then one ask for the pending


def test_t1290_websocket_answering_never_sends_the_second_request(monkeypatch):
    """The follow-up is only for a read whose WebSocket failed: a normal read keeps T-526's one request per read."""
    monkeypatch.setattr(ws_quotes, "fetch", _ws_fetch)
    liquidity.reset_quote_state()
    fresh = datetime.now(timezone.utc).isoformat()
    other = {**STOCK, "tradingsymbol": "TCS26OCT3000CE", "strike": 3000.0, "instrument_token": 9103}
    calls = []
    factory = warming_insight(calls, stock_quote(fresh, tradingsymbol="TCS26OCT3000CE"))

    async def run():
        await liquidity.prefetch_contract_quotes([other], factory, ws_factory=engine([], {}))   # engine up, book warming
        return await liquidity.fetch_contract_quote("TCS26OCT3000CE")
    quote, reason = asyncio.run(run())
    assert quote is None and "still fetching" in reason and len(option_quote_calls(calls)) == 1


def test_t1290_websocket_and_insight_both_down_is_still_no_quote(monkeypatch):
    monkeypatch.setattr(ws_quotes, "fetch", _ws_fetch)
    liquidity.reset_quote_state()
    contract = {**STOCK, "instrument_token": 9101}
    calls = []
    q = asyncio.run(_prefetch_then_quote(contract, routed(calls, None, status=503), _ws_timeout))
    assert q["verdict"] == "NO_QUOTE" and "paused for 30s" in q["reasons"][0]   # fail closed
    assert len(option_quote_calls(calls)) == 1                                 # the backoff holds: no second request
    liquidity.reset_quote_state()


def test_t1290_one_warning_per_websocket_incident_not_per_read(monkeypatch, caplog):
    import logging
    from shared.observability.incidents import IncidentLog
    monkeypatch.setattr(ws_quotes, "fetch", _ws_fetch)
    monkeypatch.setattr(ws_quotes, "_INCIDENTS", IncidentLog(ws_quotes._log, "idea_ws_quote_failed"))
    contracts = {STOCK["tradingsymbol"]: {**STOCK, "instrument_token": 9101}}
    fresh = datetime.now(timezone.utc).isoformat()
    with caplog.at_level(logging.INFO, logger=ws_quotes.__name__):
        for _ in range(3):
            assert asyncio.run(ws_quotes.fetch(contracts, _ws_timeout)) == {}
        asyncio.run(ws_quotes.fetch(contracts, engine([], {"9101": ws_tick(fresh)})))
        asyncio.run(ws_quotes.fetch(contracts, _ws_timeout))
    warnings = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    infos = [r.getMessage() for r in caplog.records if r.levelno == logging.INFO]
    assert warnings == ["idea_ws_quote_failed error=ReadTimeout repeats=counted_until_recovered"] * 2
    assert len(infos) == 1 and infos[0].startswith("idea_ws_quote_failed_recovered failures=3 ")


# --- T-1293 (live 22 Oct 10:16-10:21): ~52 pending cards flapped OK <-> LIQUIDITY_NO_QUOTE between /monitor builds ---
def _ago(seconds):
    from datetime import timedelta
    return (datetime.now(timezone.utc) - timedelta(seconds=seconds)).isoformat()


def _expire_ttl():
    for key, (at, value) in list(liquidity.CACHE.items()):
        if "|quote|" in key:
            liquidity.CACHE[key] = (at - 11.0, value)


def _pending_read(monkeypatch, contract=STOCK):
    """SIMULATED Insight answering the contract `pending` (its Kite fetch outlasts OPTION_QUOTE_WAIT) after this
    process's 10 s TTL entry for it expired."""
    _expire_ttl()
    calls = []
    q = quoted(contract, routed(calls, None, quotes={}, pending={contract["tradingsymbol"]}))
    assert len(option_quote_calls(calls)) == 1
    return q


def test_t1293_pending_answer_uses_the_last_live_quote_within_the_gate_age_with_its_cache_age(monkeypatch):
    liquidity.reset_quote_state()
    first = quoted(STOCK, routed([], stock_quote(_ago(20))))
    assert first["verdict"] == "OK" and "quote_read" not in first
    for key, (at, value) in list(liquidity.CACHE.items()):
        liquidity.CACHE[key] = (at - 12.0, value)                     # got 12 s ago; exchange timestamp ~20 s old
    q = _pending_read(monkeypatch)
    assert q["verdict"] == "OK", q["reasons"]                          # old code: NO_QUOTE 'still fetching' (blocked)
    assert q["source"] == "KITE_LIVE" and q["as_of"] == first["as_of"]
    assert q["quote_read"]["read"] == "LAST_LIVE" and q["quote_read"]["cache_age_s"] >= 12.0


def test_t1293_pending_answer_with_a_last_quote_over_the_gate_age_stays_no_quote(monkeypatch):
    liquidity.reset_quote_state()
    liquidity._store(STOCK["tradingsymbol"], clk.monotonic(), (stock_quote(_ago(75)), None))
    q = _pending_read(monkeypatch)
    assert q["verdict"] == "NO_QUOTE" and "still fetching" in q["reasons"][0] and "quote_read" not in q


def test_t1293_an_older_insight_copy_does_not_replace_a_newer_websocket_quote(monkeypatch):
    """Insight serves its last body (T-792) while the refetch queues: a copy older than the WebSocket quote already
    seen must not turn a quotable card stale; the newer one is used while it is within the gate's age."""
    liquidity.reset_quote_state()
    ws = stock_quote(_ago(5), source="KITE_WS_LIVE")
    liquidity._store(STOCK["tradingsymbol"], clk.monotonic(), (ws, None))
    _expire_ttl()
    q = quoted(STOCK, routed([], stock_quote(_ago(70))))
    assert q["verdict"] == "OK" and q["source"] == "KITE_WS_LIVE", q["reasons"]   # old code: 'stale (70s old)'
    assert q["quote_read"]["read"] == "LAST_LIVE"


def test_t1293_kite_missing_or_unlisted_is_never_covered_by_an_older_quote(monkeypatch):
    liquidity.reset_quote_state()
    liquidity._store(STOCK["tradingsymbol"], clk.monotonic(), (stock_quote(_ago(5)), None))
    _expire_ttl()
    missing = quoted(STOCK, routed([], None, quotes={}, missing={STOCK["tradingsymbol"]}))
    assert missing["verdict"] == "NO_QUOTE" and "Kite returned no quote" in missing["reasons"][0]
    _expire_ttl()
    unlisted = quoted(STOCK, routed([], None, quotes={}))
    assert unlisted["verdict"] == "NO_QUOTE" and "not an option contract" in unlisted["reasons"][0]


def test_t1296_reads_never_wait():
    # live 22 Oct 10:30: /monitor p50 7.4 s and /inbox p50 10 s while every GET waited for ~50 contracts' quotes
    # (owner 5 Nov 2026: the approve route, the one path that waited, is retired)
    import inspect
    from ideas.ideas.router import card_annotation
    source = inspect.getsource(card_annotation)
    assert "timeout=GET_QUOTE_WAIT_S" in source and card_annotation.GET_QUOTE_WAIT_S <= 1.0


# ── T-1566: no chain request for an underlying market-data does not serve ────────────────────────────────────────────
INDICES = ("BANKNIFTY", "FINNIFTY", "MIDCPNIFTY", "NIFTY")
PASSES = 20


def chain_calls(calls, symbol):
    return [c for c in calls if f"/option-chain/{symbol}" in c]


def known_list(monkeypatch, factory):
    """market-data's served list read once (the background read the first caller starts), as in production."""
    from ideas import chain_symbols
    monkeypatch.setenv("CHAIN_SYMBOLS_READ_ENABLED", "true")
    assert asyncio.run(chain_symbols.refresh("http://127.0.0.1:8004", factory)) == frozenset(INDICES)


def passes(contract, factory, symbol, n=PASSES):
    """n ideas passes, each after the TTL (the cache cleared), as a session of passes reads the quote."""
    out = []
    for _ in range(n):
        liquidity.CACHE.clear()
        out.append(quoted(contract, factory, symbol))
    return out


def test_t1566_a_stock_chain_is_never_requested_over_n_passes(monkeypatch):
    """Old code: one 400 "Unknown symbol" chain request per pass (20 here; ~19,400 a session on 23 Oct)."""
    fresh = datetime.now(timezone.utc).isoformat()
    calls = []
    factory = routed(calls, stock_quote(fresh), served=INDICES)
    known_list(monkeypatch, factory)
    results = passes(STOCK, factory, "RELIANCE")
    assert chain_calls(calls, "RELIANCE") == []
    assert len(option_quote_calls(calls)) == PASSES                   # the per-contract quote path still runs
    assert all(q["verdict"] == "OK" and q["source"] == "KITE_LIVE" for q in results)


def test_t1566_without_the_list_a_stock_is_asked_once_a_day_then_never_again(monkeypatch):
    """An older market-data (no list route) or a pass before the list is read: one 400, remembered for the day."""
    monkeypatch.setenv("CHAIN_SYMBOLS_READ_ENABLED", "true")
    fresh = datetime.now(timezone.utc).isoformat()
    calls = []
    passes(STOCK, routed(calls, stock_quote(fresh)), "RELIANCE")
    assert len(chain_calls(calls, "RELIANCE")) == 1


def test_t1566_served_index_chains_are_requested_exactly_as_before(monkeypatch):
    nifty = {**chain(ce=leg(symbol="NIFTY26OCT100CE"), ts=datetime.now(timezone.utc).isoformat()), "symbol": "NIFTY"}
    contract = {**CONTRACT, "tradingsymbol": "NIFTY26OCT100CE"}
    calls = []
    factory = routed(calls, None, chain_body=nifty, served=INDICES)
    known_list(monkeypatch, factory)
    new = passes(contract, factory, "NIFTY", n=3)
    assert chain_calls(calls, "NIFTY") == ["http://127.0.0.1:8004/api/market/option-chain/NIFTY?expiry=2026-10-27"] * 3
    assert all(q["verdict"] == "OK" and q["bid"] == 9.9 for q in new)


def test_t1566_outputs_are_identical_with_and_without_the_skipped_request(monkeypatch):
    """Before/after on one fixture: the old path (the chain asked, answered 400) and the new one (not asked) give the
    same quote block for a fresh, a stale and a missing stock quote, and the same block for a served index."""
    from ideas import chain_symbols
    fresh = datetime.now(timezone.utc).isoformat()
    nifty = {**chain(ce=leg(symbol="NIFTY26OCT100CE"), ts=fresh), "symbol": "NIFTY"}
    cases = [(STOCK, "RELIANCE", dict(quote=stock_quote(fresh))),
             (STOCK, "RELIANCE", dict(quote=stock_quote("2026-10-06T04:00:00+00:00"))),
             (STOCK, "RELIANCE", dict(quote=None)),
             ({**CONTRACT, "tradingsymbol": "NIFTY26OCT100CE"}, "NIFTY", dict(quote=None, chain_body=nifty))]
    for contract, symbol, kw in cases:
        chain_symbols.reset()
        liquidity.CACHE.clear()
        old_calls = []
        with monkeypatch.context() as m:                                # the old code: every chain is asked
            m.setattr(chain_symbols, "may_ask", lambda *a: True)
            old = quoted(contract, routed(old_calls, served=INDICES, **kw), symbol)
        chain_symbols.reset()
        liquidity.CACHE.clear()
        new_calls = []
        factory = routed(new_calls, served=INDICES, **kw)
        known_list(monkeypatch, factory)
        new = quoted(contract, factory, symbol)
        # the stale reason carries the quote age in whole seconds from the clock ("3864124s old"): two reads a second apart
        # differed (gate flake 20 Nov 2026), so the age digits are compared as one token; everything else must be identical
        def same(block):
            import json, re
            return re.sub(r"\(\d+s old\)", "(Ns old)", json.dumps(block, sort_keys=True, default=str))
        assert same(new) == same(old), (symbol, kw)
        asked = 0 if symbol == "RELIANCE" else 1
        assert len(chain_calls(old_calls, symbol)) == 1 and len(chain_calls(new_calls, symbol)) == asked


def test_t1566_other_400s_are_not_remembered_as_unserved():
    """An index answered 400 for a bad expiry ("has no contracts expiring") is asked again next pass."""
    from ideas import chain_symbols
    chain_symbols.note_answer("NIFTY", "b", 400, "NIFTY has no contracts expiring 2026-10-28")
    chain_symbols.note_answer("NIFTY", "b", 503, "Unknown symbol NIFTY")
    assert chain_symbols._refused == {}
    chain_symbols.note_answer("UPL", "b", 400, "Unknown symbol UPL")
    assert list(chain_symbols._refused) == [("b", "UPL")]


# --- T-2967: market-data's stale_quotes (T-2893) for a revisited contract 60-300 s after its last fetch ---
class _StaleRouted(RoutedClient):
    """SIMULATED market-data T-2893 answer: the contract `pending` with its last body in ``stale_quotes``."""
    def __init__(self, calls, stale):
        super().__init__(calls, None, quotes={}, pending={stale["tradingsymbol"]})
        self.stale = stale

    async def get(self, url):
        response = await super().get(url)
        if "/option-quotes" not in url:
            return response
        body = {**response.json(), "stale_quotes": {self.stale["tradingsymbol"]: self.stale}}
        return type("R", (), {"status_code": 200, "json": lambda s: body})()


def test_t2967_a_stale_last_quote_is_labelled_and_never_passes_the_gate():
    liquidity.reset_quote_state()
    _expire_ttl()
    stale = {**stock_quote(_ago(20)), "source": "KITE_STALE", "stale": True, "cache_age_seconds": 95.0}
    q = quoted(STOCK, lambda timeout: _StaleRouted([], stale))
    assert q["verdict"] == "NO_QUOTE"                                   # the gate fails closed on a stale body
    assert "still fetching" in q["reasons"][0] and "its last quote is 95 s old (stale, not used)" in q["reasons"][0]
    judged = liquidity.build_quote(liquidity.chain_from_contract_quote(stale, "RELIANCE"), STOCK, LIMITS)
    assert judged["verdict"] == "NO_QUOTE" and "not a live feed (source KITE_STALE)" in judged["reasons"][0]
    assert liquidity.pending_reason(None) == liquidity.PENDING_REASON
