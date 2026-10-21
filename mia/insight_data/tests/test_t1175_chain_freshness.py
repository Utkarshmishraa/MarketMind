"""T-1175: option-chain and index freshness per row. SIMULATED Kite only, fixed clock, no network.

Old code: a chain (or the index list) was KITE_LIVE when ANY one quote was <= 120 s old, and the label was frozen at
build time, so a chain served from the cache kept saying KITE_LIVE."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

from insight_data import chain as chain_mod
from insight_data import providers as prov
from insight_data.chain import ATM_BAND_STEPS, LIVE_MAX_AGE_SECONDS, InsightData
from insight_data.kite import KiteError
from insight_data.options import IST
from insight_data.providers import KiteProvider, SelectionStore, SourceRouter

NOW = datetime(2026, 10, 5, 11, 0, tzinfo=IST)          # a trading day, F&O session open
FRESH, OLD = "2026-10-05 10:59:59", "2026-10-05 10:50:00"   # 1 s and 600 s before NOW
STRIKES = list(range(22000, 22850, 50))                  # spot 22421.95 -> ATM 22400; far OTM 22800


class StrikeKite:
    """SIMULATED Kite: NIFTY strikes 22000-22800, one expiry, a timestamp per strike."""
    last_error = None

    def __init__(self, stamp_for):
        self.stamp_for = stamp_for          # strike -> Kite timestamp string
        self.fail = False
        self.index_stamps = {"NSE:NIFTY 50": FRESH}

    async def instruments(self, exchange="NFO"):
        return [{"name": "NIFTY", "instrument_type": t, "segment": "NFO-OPT", "expiry": "2026-10-06", "strike": str(k),
                 "tradingsymbol": f"NIFTY26O06{k}{t}", "instrument_token": f"{k}{t}", "lot_size": "65"}
                for k in STRIKES for t in ("CE", "PE")]

    async def quote(self, names):
        if self.fail and any(n.startswith("NFO:") for n in names):
            raise KiteError("Kite request failed: ReadTimeout", "DISCONNECTED")
        out = {}
        for n in names:
            if n == "NSE:NIFTY 50":
                out[n] = {"last_price": 22421.95, "ohlc": {"close": 22400.0}, "timestamp": self.index_stamps.get(n, FRESH)}
            elif n in self.index_stamps:
                out[n] = {"last_price": 50000.0, "ohlc": {"close": 49900.0}, "timestamp": self.index_stamps[n]}
            elif n.startswith("NFO:"):
                strike = int(n[len("NFO:NIFTY26O06"):-2])
                out[n] = {"last_price": 100.0, "ohlc": {"close": 90.0}, "oi": 5000, "volume": 10,
                          "timestamp": self.stamp_for(strike)}
        return out

    async def historical(self, token, interval, start, end, oi=True):
        return [["2026-10-01T00:00:00+0530", 1, 1, 1, 1, 0, 4000]]


class Clock:
    def __init__(self):
        self.t, self.now = 1000.0, NOW


@pytest.fixture
def clock(monkeypatch):
    c = Clock()
    monkeypatch.setattr(chain_mod, "datetime", type("D", (datetime,), {"now": staticmethod(lambda tz=None: c.now)}))
    monkeypatch.setattr(chain_mod, "time", SimpleNamespace(monotonic=lambda: c.t))
    monkeypatch.setattr(prov, "credentials", lambda: ("key", "token"))
    return c


def _chain(kite, **kw):
    return asyncio.run(InsightData(kite, ttl=0).option_chain("NIFTY", **kw))


def test_one_fresh_far_otm_quote_with_stale_atm_is_not_live(clock):
    chain = _chain(StrikeKite(lambda k: FRESH if k == 22800 else OLD))
    assert chain["atm_strike"] == 22400.0
    assert chain["source"] == "KITE_STALE"                       # old code: KITE_LIVE (one quote <= 120 s)
    assert chain["freshness"]["band_age_seconds"] == 600.0 and chain["freshness"]["band_rows"] == 2 * ATM_BAND_STEPS + 1
    far = next(r for r in chain["strikes"] if r["strikePrice"] == 22800)
    atm = next(r for r in chain["strikes"] if r["strikePrice"] == 22400)
    assert far["age_seconds"] == 1.0 and far["CE"]["age_seconds"] == 1.0
    assert atm["age_seconds"] == 600.0 and atm["PE"]["age_seconds"] == 600.0


def test_a_fresh_atm_band_is_live_even_when_far_strikes_are_old(clock):
    band = range(22400 - 50 * ATM_BAND_STEPS, 22400 + 50 * ATM_BAND_STEPS + 1, 50)
    chain = _chain(StrikeKite(lambda k: FRESH if k in band else OLD))
    assert chain["source"] == "KITE_LIVE" and chain["freshness"]["reason"] is None
    assert all(r["age_seconds"] is not None for r in chain["strikes"])   # every row carries its own age


def test_an_atm_leg_without_a_timestamp_fails_closed(clock):
    chain = _chain(StrikeKite(lambda k: None if k == 22400 else FRESH))
    assert chain["source"] == "KITE_STALE" and chain["freshness"]["band_age_seconds"] is None


def test_out_of_session_the_chain_is_closed(clock):
    clock.now = datetime(2026, 10, 5, 18, 0, tzinfo=IST)
    assert _chain(StrikeKite(lambda k: FRESH))["source"] == "KITE_CLOSED"


def _router(kite, tmp_path):
    data = InsightData(kite, ttl=3.0)
    return data, SourceRouter([KiteProvider(data)], SelectionStore(tmp_path / "sources.json"))


def test_a_served_chain_whose_atm_band_aged_past_the_limit_is_stale(clock, tmp_path):
    """Old code: the label was set at build time; a cached chain served later still said KITE_LIVE."""
    kite = StrikeKite(lambda k: FRESH)
    data, router = _router(kite, tmp_path)

    async def run():
        first = await router.option_chain("NIFTY")
        clock.t += 1                                          # inside the TTL: the same build
        clock.now = NOW + timedelta(seconds=LIVE_MAX_AGE_SECONDS + 5)
        return first, await router.option_chain("NIFTY")

    first, later = asyncio.run(run())
    assert first["source"] == "KITE_LIVE" and first["served_stale"] is False
    assert later["timestamp"] == first["timestamp"]           # the chain's own Kite stamp, never restamped
    assert later["source"] == "KITE_STALE" and later["freshness"]["band_age_seconds"] == LIVE_MAX_AGE_SECONDS + 6


def test_a_chain_served_after_its_rebuild_failed_is_stale(clock, tmp_path):
    kite = StrikeKite(lambda k: FRESH)
    data, router = _router(kite, tmp_path)

    async def run():
        await router.option_chain("NIFTY")
        kite.fail = True
        clock.t += 5                                          # past the TTL: served from cache, rebuild fails
        await router.option_chain("NIFTY")
        await data._refresh_tasks["chain:NIFTY:"]
        return await router.option_chain("NIFTY")

    served = asyncio.run(run())
    assert served["served_stale"] is True and served["refresh_error"]
    assert served["source"] == "KITE_STALE"                   # old code: KITE_LIVE


def test_index_rows_carry_their_own_age_and_label(clock):
    kite = StrikeKite(lambda k: FRESH)
    data = InsightData(kite, ttl=0)
    others = [cfg["zerodha_symbol"] for sym, cfg in data.symbols.items() if sym != "NIFTY"]
    kite.index_stamps.update({inst: OLD for inst in others})

    result = asyncio.run(data.indices())

    rows = {r["symbol"]: r for r in result["indices"]}
    assert rows["NIFTY"]["source"] == "KITE_LIVE" and rows["NIFTY"]["age_seconds"] == 1.0
    assert others and all(r["source"] == "KITE_STALE" and r["age_seconds"] == 600.0
                          for sym, r in rows.items() if sym != "NIFTY")
    assert result["source"] == "KITE_STALE"                   # old code: KITE_LIVE (the freshest row decided)
    kite.index_stamps.update({inst: FRESH for inst in others})
    assert asyncio.run(data.indices())["source"] == "KITE_LIVE"
