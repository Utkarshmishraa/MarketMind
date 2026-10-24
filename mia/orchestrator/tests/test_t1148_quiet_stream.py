"""T-1148 (owner 24 Oct 2026: "lets get data from stream as that's more reliable and fast"), decisions side.

1. A DISPLAY read (exit values, display quotes) of a contract the engine stream holds with no update since (QUIET:
   connected, held, today's packet) answers from the stream, labelled "last trade HH:MM", never STALE, and sends NO
   request to market-data's REST option-quote batch.
2. The approval check is unchanged and fails closed: the waiting read (worker pass, approval) still asks REST for a
   quiet contract, the quiet book is never stored in the gate cache, and a STREAM_QUIET read is never "fresh".
3. Every contract a reader quotes is leased: ideas past their first target (T1..T3, TRIGGERED) and WATCH_ONLY ideas.
4. The decisions quote reader keeps a quiet stock VALID with its label (the T-1327 rule), a stale REST one STALE.
Every quote here is SIMULATED; no Kite, no network, no orders."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone

import httpx
import pytest

from orchestrator import clock as clk
from orchestrator.ideas import liquidity, ws_quotes

PREFETCH = liquidity.prefetch_contract_quotes   # the real read (conftest stubs it for other tests)
QUIET = {"tradingsymbol": "ABB26NOV5400CE", "instrument_token": 3333, "lot_size": 125, "strike": 5400.0,
         "option_type": "CE"}


def _packet(age: float) -> dict:
    at = datetime.now(timezone.utc) - timedelta(seconds=age)
    return {"ltp": 42.5, "bid": 42.0, "ask": 43.0, "volume": 25000, "oi": 180000, "exchange_ts": at.isoformat(),
            "last_trade_ts": (at - timedelta(seconds=2)).isoformat(), "age_s": age}


class _Engine:
    """SIMULATED engine /ticks/latest: QUIET holds the contract on a connected socket, last packet ``age`` s ago."""

    def __init__(self, age: float = 95.0, connected: bool = True):
        self.age, self.connected, self.reads = age, connected, 0

    def __call__(self, timeout):
        engine = self

        class _Client:
            async def __aenter__(self):
                return self

            async def __aexit__(self, *exc):
                return False

            async def get(self, url, params=None):
                engine.reads += 1
                body = {"ws": {"connected": engine.connected, "state": "connected", "symbol_live_after_s": 180.0},
                        "ticks": {str(QUIET["instrument_token"]): _packet(engine.age)},
                        "subscribed": [QUIET["instrument_token"]]}
                return httpx.Response(200, json=body)
        return _Client()


@pytest.fixture
def rest(monkeypatch):
    calls = []

    async def load_batch(symbols, client_factory):
        calls.append(list(symbols))
        now, stamp = clk.monotonic(), datetime.now(timezone.utc).isoformat()
        answers = {s: ({"tradingsymbol": s, "source": "KITE_LIVE", "timestamp": stamp, "lot_size": 125, "strike": 5400.0,
                        "option_type": "CE", "leg": {"tradingsymbol": s, "bidprice": 41.5, "askPrice": 42.5,
                                                     "lastPrice": 42.0, "totalTradedVolume": 26000,
                                                     "openInterest": 181000}}, None) for s in symbols}
        for s, answer in answers.items():
            liquidity._store(s, now, answer)
        return answers
    monkeypatch.setattr(liquidity, "_load_batch", load_batch)
    monkeypatch.setattr(liquidity, "prefetch_contract_quotes", PREFETCH)
    monkeypatch.setattr(liquidity._TAPE, "record", lambda quote: None)
    return calls


def test_a_quiet_contract_on_a_connected_stream_is_labelled_last_trade_and_not_sent_to_rest(rest):
    """Old code: the quiet book (95 s since its last packet) was dropped, the contract went to REST in the background
    and the display row said UNAVAILABLE "being fetched" (or STALE from an old copy)."""
    async def run():
        answers = await liquidity.prefetch_contract_quotes([QUIET], ws_factory=_Engine(), wait=False)
        await asyncio.sleep(0)   # a background batch would have started by now
        return answers
    answers = asyncio.run(run())
    answer = answers[QUIET["tradingsymbol"]]
    assert rest == []                                                        # no REST for a contract on the stream
    shown = liquidity.display_quote(answer, clk.now())
    assert shown["state"] == "LAST_TRADE" and shown["ltp"] == 42.5 and shown["bid"] == 42.0
    assert shown["label"].startswith("last trade ") and shown["label"].endswith("· Kite stream (no update since)")
    assert shown["age_s"] < 5                                                # as of the stream's check, not 95 s STALE
    assert shown["last_update_at"] and shown["last_trade_at"]
    value = liquidity.exit_value({"tradingsymbol": QUIET["tradingsymbol"], "quantity": 125, "ltp": 42.5}, answer, clk.now())
    assert value["basis"] == "BEST_BID" and value["price"] == 42.0 and value["label"] == shown["label"]


def test_the_approval_read_still_needs_a_recent_book_or_a_fresh_rest_read(rest):
    """The waiting read (worker pass, approval) of the same quiet contract asks REST and judges the REST answer; the
    quiet book is never stored for the gate, and a STREAM_QUIET read is never fresh."""
    answers = asyncio.run(liquidity.prefetch_contract_quotes([QUIET], ws_factory=_Engine()))
    assert rest == [[QUIET["tradingsymbol"]]]
    quote, _ = answers[QUIET["tradingsymbol"]]
    assert quote["leg"]["bidprice"] == 41.5 and "stream" not in quote          # the REST book, not the quiet one
    assert liquidity.read_state(answers[QUIET["tradingsymbol"]], clk.now())[0] is True
    quiet_copy = liquidity._with_read(ws_quotes.quiet_quote(QUIET["tradingsymbol"], QUIET, _packet(95.0), clk.now()),
                                      "STREAM_QUIET", 0.0)
    fresh, why, _age = liquidity.read_state((quiet_copy, None), clk.now())
    assert fresh is False and "STREAM_QUIET" in why


def test_a_quiet_book_is_never_stored_in_the_gate_cache(rest):
    asyncio.run(liquidity.prefetch_contract_quotes([QUIET], ws_factory=_Engine(), wait=False))
    assert liquidity._cached(QUIET["tradingsymbol"]) == (None, None)
    assert asyncio.run(liquidity.fetch_contract_quote(QUIET["tradingsymbol"]))[0] is None   # card verdict: NO_QUOTE


def test_a_quiet_contract_the_stream_cannot_vouch_for_still_goes_to_rest(rest):
    for engine in (_Engine(connected=False), _Engine(age=400.0)):
        rest.clear()

        async def run():
            answers = await liquidity.prefetch_contract_quotes([QUIET], ws_factory=engine, wait=False)
            await asyncio.sleep(0.05)
            return answers
        answers = asyncio.run(run())
        assert rest == [[QUIET["tradingsymbol"]]], engine.__dict__
        assert liquidity.display_quote(answers[QUIET["tradingsymbol"]], clk.now())["state"] != "LAST_TRADE"
        liquidity.CACHE.clear()
        liquidity.reset_quote_state()


def test_every_contract_a_reader_quotes_is_leased():
    """Old code: only ACTIVE ideas were tier D and PENDING / APPROACHING / WATCH tier C; an idea past its first target
    (T1) and a WATCH_ONLY idea were never leased, so their quotes went to Kite REST."""
    from orchestrator.ideas.service import ENTRY_PENDING_STATUSES
    from orchestrator.ideas.stream_leases import lease_targets

    def idea(status, token):
        return {"kind": "OPTION", "status": status,
                "contract": {"instrument_token": token, "tradingsymbol": f"ABB26NOV{token}CE", "exchange": "NFO"}}
    targets = lease_targets([idea("T1", 11), idea("ACTIVE", 12)], [idea("TRIGGERED", 13), idea("WATCH_ONLY", 14),
                                                                     idea("PENDING", 15), idea("CLOSED", 16)], [],
                            ENTRY_PENDING_STATUSES)
    assert set(targets["D"]) == {11, 12, 13} and set(targets["C"]) == {14, 15}


def test_the_decisions_quote_reader_keeps_a_quiet_stock_valid_with_its_label(tmp_path, monkeypatch):
    from orchestrator.providers import ProviderManager
    from orchestrator.storage import Repository
    from orchestrator.tests.test_ws_a_supervisor import make_settings
    monkeypatch.setenv("KITE_LIMITER_DIR", str(tmp_path / "lim"))
    monkeypatch.setenv("KITE_QUOTE_CACHE_SECONDS", "0")
    settings = make_settings(tmp_path / "o.sqlite3")
    old = (datetime.now(timezone.utc) - timedelta(seconds=300)).isoformat()

    def handler(request):
        return httpx.Response(200, json={"provider": "KITE", "mode": "MONITOR_ONLY", "quotes": {
            "NSE:QUIET": {"last_price": 10.0, "timestamp": old, "ohlc": {"close": 9.0}, "feed": "KITE_WEBSOCKET",
                          "stream": {"state": "QUIET", "label": "last trade 10:58 · Kite stream (no update since)"}},
            "NSE:OLD": {"last_price": 10.0, "timestamp": old, "ohlc": {"close": 9.0}, "feed": "KITE_REST"}}})

    async def main():
        repo = Repository(settings.database_path)
        repo.initialize()
        manager = ProviderManager(settings, repo, httpx.AsyncClient(transport=httpx.MockTransport(handler)))
        manager.zerodha_credentials = lambda: ("k", "t")
        return await manager.fetch_zerodha_quotes(["NSE:QUIET", "NSE:OLD"])
    rows = {r["instrument"]: r for r in asyncio.run(main())}
    assert rows["NSE:QUIET"]["status"] == "VALID" and rows["NSE:QUIET"]["feed"] == "KITE_WEBSOCKET"
    assert rows["NSE:QUIET"]["price_label"].startswith("last trade 10:58")
    assert rows["NSE:OLD"]["status"] == "STALE"                               # a REST copy 5 min old stays STALE
