"""T-3336 / T-3328 (live 12 Nov: option-quotes 978 ms, option-context 630 ms; the Kite quote family's busiest minute 26
calls, 21 s waited): every chain build asked Kite REST for the index spot and then for the strike window, two /quote
calls one after the other on the shared 1/s budget. The spot now comes from the engine stream when its tick is LIVE;
a stale packet, no packet or no engine leaves the REST read exactly as before.
SIMULATED Kite (counts calls), SIMULATED engine ticks, fixed IST clock; no network, no orders."""
import asyncio
from datetime import datetime, timedelta

from market_data import chain as chain_mod
from market_data.chain import InsightData
from market_data.options import IST

NOW = datetime(2026, 10, 5, 11, 0, 5, tzinfo=IST)   # Monday 5 Oct 2026, in session
EXPIRY = "2026-10-06"
NIFTY_TOKEN = 256265                                  # SIMULATED token of NSE:NIFTY 50


class Kite:
    """SIMULATED Kite: the NSE dump (the index) and NIFTY options 23000-25000; every /quote call is counted."""
    last_error = None

    def __init__(self):
        self.quote_calls: list[list[str]] = []
        self.nfo = [{"name": "NIFTY", "instrument_type": side, "segment": "NFO-OPT", "expiry": EXPIRY,
                     "strike": str(k), "tradingsymbol": f"NIFTY26O06{k}{side}", "instrument_token": str(k * 10 + i),
                     "lot_size": "75"}
                    for k in range(23000, 25001, 100) for i, side in enumerate(("CE", "PE"))]

    async def instruments(self, exchange="NFO"):
        if exchange == "NSE":
            return [{"instrument_token": str(NIFTY_TOKEN), "tradingsymbol": "NIFTY 50", "segment": "INDICES"}]
        return self.nfo

    async def quote(self, names):
        self.quote_calls.append(list(names))
        return {n: {"last_price": 24000.0 if n.startswith("NSE:") else 120.0, "oi": 5000, "volume": 900,
                    "timestamp": "2026-10-05 11:00:00",
                    "depth": {"buy": [{"price": 119.5, "quantity": 75}], "sell": [{"price": 120.5, "quantity": 75}]}}
                for n in names}


def _tick(age: float, ltp: float) -> dict:
    at = NOW - timedelta(seconds=age)
    return {"ltp": ltp, "exchange_ts": at.isoformat(), "last_trade_ts": at.isoformat(), "age_s": age,
            "prev_close": 23900.0}


def _data(monkeypatch, tick: dict | None):
    monkeypatch.setattr(chain_mod, "datetime", type("D", (datetime,), {"now": staticmethod(lambda tz=None: NOW)}))
    for rule in ("quiet_since", "options_quiet_since"):
        monkeypatch.setattr(chain_mod.shared.session, rule, lambda now, schedule=None: None)
    kite = Kite()
    data = InsightData(kite, ttl=3.0)
    data._ensure_prev_oi = lambda *_a: None        # previous-session OI: not what this test measures
    asked = []

    async def engine_ticks(tokens, tier="C"):
        asked.append((list(tokens), tier))
        ticks = {str(NIFTY_TOKEN): tick} if tick else {}
        return {"ws": {"state": "connected", "connected": True, "symbol_live_after_s": 180.0}, "ticks": ticks,
                "subscribed": [NIFTY_TOKEN] if tick else []}

    data.engine_ticks = engine_ticks
    return kite, data, asked


def test_a_live_index_tick_prices_the_chain_with_one_kite_call(monkeypatch):
    kite, data, asked = _data(monkeypatch, _tick(0.5, 24030.0))
    chain = asyncio.run(data.option_chain("NIFTY", recorded=True))
    assert len(kite.quote_calls) == 1                               # old code: index spot + strike window = 2 calls
    assert all(n.startswith("NFO:") for n in kite.quote_calls[0])
    assert chain["spot_price"] == 24030.0 and chain["strikes"]
    assert asked and asked[0] == ([NIFTY_TOKEN], "V")
    assert data.quote_counts["stream_live"] == 1


def test_a_stale_index_tick_leaves_the_spot_to_kite_rest(monkeypatch):
    kite, data, _ = _data(monkeypatch, _tick(45.0, 24030.0))      # older than ENGINE_TICK_MAX_AGE: not LIVE
    chain = asyncio.run(data.option_chain("NIFTY", recorded=True))
    assert kite.quote_calls[0] == ["NSE:NIFTY 50"] and len(kite.quote_calls) == 2
    assert chain["spot_price"] == 24000.0


def test_without_the_engine_the_spot_is_the_rest_read_as_before(monkeypatch):
    kite, data, _ = _data(monkeypatch, None)
    data.engine_ticks = None
    chain = asyncio.run(data.option_chain("NIFTY", recorded=True))
    assert kite.quote_calls[0] == ["NSE:NIFTY 50"] and chain["spot_price"] == 24000.0
