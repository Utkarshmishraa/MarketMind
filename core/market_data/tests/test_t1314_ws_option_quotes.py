"""T-1314 (T-1305 live profile 22 Oct 2026: option-quotes waited its full 2.0 s on Kite REST, the Kite quote budget
at ~80%): a contract with a fresh, two-sided signal-engine tick is answered from it with NO Kite REST call; a stale,
one-sided or missing tick, an engine failure or a closed market falls back to REST. SIMULATED Kite and ticks."""
import asyncio
from datetime import datetime

from market_data import chain as chain_mod
from market_data.chain import InsightData, engine_base
from market_data.domain.chain_view import FEED_REST, FEED_WS, tick_quote
try:
    from .test_option_quote import NOW, StockKite
except ImportError:                                                     # pragma: no cover
    from test_option_quote import NOW, StockKite

SYMBOL = "RELIANCE26OCT1400CE"     # instrument_token "1" in StockKite


def tick(age=0.4, **over):
    t = {"ltp": 21.55, "bid": 21.5, "ask": 21.6, "volume": 3_500_000, "oi": 1_260_000, "prev_close": 20.0,
         "exchange_ts": "2026-10-05T05:29:59+00:00", "last_trade_ts": "2026-10-05T05:29:58+00:00", "age_s": age}
    t.update(over)
    return {k: v for k, v in t.items() if v is not None}


def setup(monkeypatch, ticks=None, fail=False, now=NOW):
    monkeypatch.setattr(chain_mod, "datetime", type("D", (datetime,), {"now": staticmethod(lambda tz=None: now)}))
    kite = StockKite()
    data = InsightData(kite, ttl=3.0)
    asked = []

    async def engine_ticks(tokens):
        asked.append(list(tokens))
        if fail:
            raise OSError("connection refused")
        return ticks or {}

    data.engine_ticks = engine_ticks
    return data, kite, asked


def test_a_fresh_tick_answers_without_a_kite_rest_call(monkeypatch):
    data, kite, asked = setup(monkeypatch, {"1": tick()})
    result = asyncio.run(data.option_quotes([SYMBOL]))
    # T-4137: what T-1314 proves is the path, not a wall-clock time (the old 0.1 s bound failed at 0.101 s under the
    # precheck's load; the SIMULATED Kite answers at once, so the clock never measured a REST wait): no Kite /quote
    # call, no contract queued for a REST fetch, no fetch ever started to wait on
    assert kite.quotes == [] and asked == [[1]]                         # old code: one Kite /quote call, up to 2.0 s
    assert data._optquote_wanted == {} and data._optquote_flights._flights == []
    body = result["quotes"][SYMBOL]
    assert body["feed"] == FEED_WS and body["source"] == "KITE_LIVE" and body["provider"] == "KITE"
    assert body["timestamp"] == "2026-10-05T10:59:59+05:30"
    leg = body["leg"]
    assert (leg["bidprice"], leg["askPrice"], leg["lastPrice"]) == (21.5, 21.6, 21.55)
    assert (leg["totalTradedVolume"], leg["openInterest"], leg["change"]) == (3_500_000, 1_260_000, 1.55)
    assert leg["lastTradeTime"] == "2026-10-05T10:59:58+05:30"
    assert "bidQty" not in leg and "askQty" not in leg   # T-3514: the tick carries none: never tick_quote's placeholder
    assert result["pending"] == [] and result["missing"] == []


def test_t3514_the_ticks_best_level_quantities_reach_the_leg(monkeypatch):
    data, _, _ = setup(monkeypatch, {"1": tick(bid_qty=1500, ask_qty=750)})
    leg = asyncio.run(data.option_quotes([SYMBOL]))["quotes"][SYMBOL]["leg"]
    assert (leg["bidQty"], leg["askQty"]) == (1500, 750)


def test_a_stale_tick_falls_back_to_kite_rest(monkeypatch):
    data, kite, _ = setup(monkeypatch, {"1": tick(age=30.0)})
    result = asyncio.run(data.option_quotes([SYMBOL]))
    assert kite.quotes == [[f"NFO:{SYMBOL}"]] and result["quotes"][SYMBOL]["feed"] == FEED_REST


def test_a_one_sided_tick_falls_back_to_kite_rest(monkeypatch):
    data, kite, _ = setup(monkeypatch, {"1": tick(ask=None)})
    asyncio.run(data.option_quotes([SYMBOL]))
    assert kite.quotes == [[f"NFO:{SYMBOL}"]]


def test_an_engine_failure_falls_back_and_the_engine_is_skipped_for_a_while(monkeypatch):
    data, kite, asked = setup(monkeypatch, fail=True)

    async def twice():
        first = await data.option_quotes([SYMBOL])
        data._cache.clear()
        await data.option_quotes([SYMBOL])
        return first

    first = asyncio.run(twice())
    assert first["quotes"][SYMBOL]["feed"] == FEED_REST
    assert len(asked) == 1 and len(kite.quotes) == 2                    # backed off: no engine read on the second call


def test_a_closed_market_never_asks_the_engine(monkeypatch):
    data, kite, asked = setup(monkeypatch, {"1": tick()}, now=datetime(2026, 10, 5, 18, 0, tzinfo=NOW.tzinfo))
    asyncio.run(data.option_quotes([SYMBOL]))
    assert asked == [] and len(kite.quotes) == 1


def test_tick_quote_never_invents_a_field():
    assert tick_quote(tick(bid=None)) is None and tick_quote(tick(exchange_ts=None)) is None
    assert tick_quote(tick(ltp=0)) is None and tick_quote("x") is None
    q = tick_quote(tick(volume=None, oi=None, prev_close=None, last_trade_ts=None))
    assert set(q) == {"last_price", "timestamp", "depth"}


def test_engine_url_is_loopback_or_the_live_signals_service_only(monkeypatch):
    for ok in ("http://127.0.0.1:8005", "http://collector:8005", "http://localhost:8005/"):
        monkeypatch.setenv("SIGNAL_ENGINE_URL", ok)
        assert engine_base() == ok.rstrip("/")
    for bad in ("http://evil.example:8005", "https://127.0.0.1:8005", "http://u:p@127.0.0.1:8005", "http://x:bad"):
        monkeypatch.setenv("SIGNAL_ENGINE_URL", bad)
        assert engine_base() is None
