"""13 Nov 2026 (live in session: monitor_build_slow total_s=5.259 annotate=5.058 annotate.row.equity_quote=21.929
cumulative): the card annotation read each live stock entry row's price with its own market-data /api/market/quotes call;
a stock outside the WebSocket book goes to Kite REST /quote (paced, T-3440), so the rows queued behind each other. Now
every stock row of one read is priced by ONE batched quotes call (liquidity.equity_quotes, 50 symbols per call, the
route's limit), and each symbol's answer is exactly the old single-symbol answer (OK, pending, missing, no time, zero,
closed market, unreadable, no stock). Fixed clock, a fake market-data client that counts its HTTP calls."""
from __future__ import annotations

import asyncio
from datetime import timedelta
from urllib.parse import parse_qs, urlsplit

from ideas.ideas import liquidity
from ideas.tests.test_t362_fail_closed import NOW, app  # noqa: F401 (fixture)

OK_ROW = {"last_price": 101.25, "timestamp": "2026-10-07 10:34:58", "feed": "KITE_WEBSOCKET"}
OK_QUOTE = {"ltp": 101.25, "as_of": "2026-10-07T10:34:58+05:30", "source": "KITE_WEBSOCKET"}
EXPECTED = {   # the old single-symbol answers, written from equity_quote's contract
    "OKAY": (OK_QUOTE, None),
    "PEND": (None, "the live price is still being fetched"),
    "MISS": (None, "no live price was returned for it"),
    "NOTIME": (None, "the live price has no time"),
    "ZERO": (None, "the live price is missing or zero"),
}


def market_body(names: list[str]) -> dict:
    rows = {"NSE:OKAY": OK_ROW, "NSE:NOTIME": {"last_price": 100.0, "timestamp": ""},
            "NSE:ZERO": {"last_price": 0, "timestamp": "2026-10-07 10:34:58"}}
    quotes = {n: rows[n] for n in names if n in rows}
    quotes.update({n: {"last_price": 500.0, "timestamp": "2026-10-07 10:34:55", "feed": "KITE_REST"}
                   for n in names if n.startswith("NSE:S")})
    return {"quotes": quotes, "pending": [n for n in names if n == "NSE:PEND"], "missing": []}


class FakeMarketData:
    """A market-data stand-in: answers /api/market/quotes like the real route (repeated ``symbols``) and counts calls."""

    def __init__(self, fail: Exception | None = None):
        self.urls: list[str] = []
        self.fail = fail

    def __call__(self, timeout):
        fake = self

        class Response:
            def __init__(self, body):
                self.status_code, self.body = 200, body

            def json(self):
                return self.body

        class Client:
            async def __aenter__(self):
                return self

            async def __aexit__(self, *exc):
                return False

            async def get(self, url):
                fake.urls.append(url)
                if fake.fail is not None:
                    raise fake.fail
                assert urlsplit(url).path == "/api/market/quotes"
                names = parse_qs(urlsplit(url).query)["symbols"]
                assert len(names) <= 50   # the route's own limit
                return Response(market_body(names))
        return Client()


def test_each_symbols_answer_is_the_single_symbol_answer_in_one_call():
    fake = FakeMarketData()
    got = asyncio.run(liquidity.equity_quotes(["okay", "PEND", "MISS", "NOTIME", "ZERO", "BAD SYMBOL!", None, "OKAY"],
                                              client_factory=fake))
    assert len(fake.urls) == 1                                            # old code: one call per symbol
    assert {k: got[k] for k in EXPECTED} == EXPECTED
    assert got["BAD SYMBOL!"] == got[""] == (None, "the card names no NSE stock")
    for symbol, answer in EXPECTED.items():                               # the single read is the same function
        single = FakeMarketData()
        assert asyncio.run(liquidity.equity_quote(symbol, client_factory=single)) == answer
        assert len(single.urls) == 1 and single.urls[0].endswith(f"/api/market/quotes?symbols=NSE%3A{symbol}")


def test_a_closed_market_or_an_unreadable_read_fails_closed_per_symbol(monkeypatch):
    down = FakeMarketData(fail=RuntimeError("down"))
    got = asyncio.run(liquidity.equity_quotes(["OKAY", "MISS"], client_factory=down))
    assert got == {s: (None, "the live price could not be read (RuntimeError)") for s in ("OKAY", "MISS")}
    monkeypatch.setattr(liquidity, "quiet_since", lambda now: now)
    closed = FakeMarketData()
    got = asyncio.run(liquidity.equity_quotes(["OKAY", "MISS"], client_factory=closed))
    assert got == {s: (None, "the market is closed, so there is no live price") for s in ("OKAY", "MISS")}
    assert closed.urls == []
    assert asyncio.run(liquidity.equity_quote("OKAY", client_factory=closed)) == got["OKAY"]


def test_more_than_fifty_symbols_are_read_in_chunks_of_fifty():
    fake = FakeMarketData()
    got = asyncio.run(liquidity.equity_quotes([f"S{i:03d}" for i in range(120)], client_factory=fake))
    assert len(fake.urls) == 3 and len(got) == 120 and all(q is not None for q, _ in got.values())


def test_twenty_stock_rows_of_one_read_cost_one_quotes_call(app, monkeypatch):   # noqa: F811 (fixture)
    client, store, _ = app
    fake = FakeMarketData()
    monkeypatch.setattr(liquidity, "_client", fake)
    from backtest.core.gate_store import gate_config_version
    at = (NOW["t"] - timedelta(minutes=5)).isoformat()
    for i in range(20):
        payload = {"idea_id": f"idea-s{i}", "kind": "EQUITY", "event_type": "NEW_IDEA", "price": 500.0, "side": "BUY",
                   "symbol": f"S{i:02d}", "detail": {"stop": 485.0, "targets": [530.0, 545.0]},
                   "backtest_gate": {"verdict": "ELIGIBLE", "config_version": gate_config_version(),
                                     "source": "SIMULATED_TEST_FIXTURE"}}
        store.inbox.accept(event_id=f"s{i}", source="IDEAS", category="STOCK_IDEA", title=f"SIMULATED s{i}",
                           message="SIMULATED", symbol=f"S{i:02d}", event_at=at, payload=payload)
    items = {i["event_id"]: i for i in client.get("/api/ideas/inbox").json()["items"]}
    assert len(fake.urls) == 1, fake.urls                                 # old code: 20 calls
    assert sorted(parse_qs(urlsplit(fake.urls[0]).query)["symbols"]) == [f"NSE:S{i:02d}" for i in range(20)]
    for i in range(20):
        assert items[f"s{i}"]["equity_quote"] == {"ltp": 500.0, "as_of": "2026-10-07T10:34:55+05:30",
                                                  "source": "KITE_REST"}
