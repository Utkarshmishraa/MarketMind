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
    assert q["verdict"] == "NO_QUOTE" and len(calls) == 1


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
    monkeypatch.setattr(liquidity, "fetch_chain", fake_chain)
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
