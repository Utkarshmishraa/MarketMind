"""T-2995 / T-3173 (live 6 Nov: option-quotes 1,657 ms in the first hour, the steady p95 led by option-quotes): the
Recorder's chain build quotes every strike of the window from Kite each minute, but option-quotes never used those
answers, so a liquidity read of a chain contract waited on a Kite /quote call of its own (a 1/s budget shared with the
Recorder). Now the chain build's bodies are held as option-quote bodies: a read of a chain contract is answered with
NO new Kite call. Also one scan of the NFO list serves both the chain and the option-quote index.
SIMULATED Kite (counts calls), fixed IST clock, no network, no orders."""
import asyncio
from datetime import datetime

from market_data import chain as chain_mod
from market_data.chain import InsightData
from market_data.options import IST

NOW = datetime(2026, 10, 5, 11, 0, 5, tzinfo=IST)   # Monday 5 Oct 2026, in session
EXPIRY = "2026-10-06"


class CountingKite:
    """SIMULATED Kite: NIFTY options 21000-27000; every /quote and instrument-list call is counted."""

    def __init__(self):
        self.quote_calls: list[list[str]] = []
        self.rows = [{"name": "NIFTY", "instrument_type": side, "segment": "NFO-OPT", "expiry": EXPIRY,
                      "strike": str(k), "tradingsymbol": f"NIFTY26O06{k}{side}", "instrument_token": str(k * 10 + i),
                      "lot_size": "75"}
                     for k in range(21000, 27001, 100) for i, side in enumerate(("CE", "PE"))]

    async def instruments(self, exchange="NFO"):
        return self.rows

    async def quote(self, names):
        self.quote_calls.append(list(names))
        return {n: {"last_price": 24000.0 if n.startswith("NSE:") else 120.0, "oi": 5000, "volume": 900,
                    "timestamp": "2026-10-05 11:00:00",
                    "depth": {"buy": [{"price": 119.5, "quantity": 75}], "sell": [{"price": 120.5, "quantity": 75}]}}
                for n in names}


def _data(monkeypatch):
    monkeypatch.setattr(chain_mod, "datetime", type("D", (datetime,), {"now": staticmethod(lambda tz=None: NOW)}))
    for rule in ("quiet_since", "options_quiet_since"):   # in session (T-3263: option reads use the options rule)
        monkeypatch.setattr(chain_mod.shared.session, rule, lambda now, schedule=None: None)
    kite = CountingKite()
    data = InsightData(kite, ttl=3.0)
    data.engine_ticks = None                       # REST path only
    data._ensure_prev_oi = lambda *_a: None        # previous-session OI: not what this test measures
    return kite, data


def test_a_contract_the_chain_build_just_quoted_needs_no_kite_call_of_its_own(monkeypatch):
    kite, data = _data(monkeypatch)
    atm = ["NIFTY26O0624000CE", "NIFTY26O0624000PE", "NIFTY26O0624100CE"]

    async def run():
        chain = await data.option_chain("NIFTY", recorded=True)     # the Recorder's minute build
        built = len(kite.quote_calls)
        got = await data.option_quotes(atm, wait=0.0)               # the liquidity read: must not wait on Kite
        return chain, built, got

    chain, built, got = asyncio.run(run())
    assert chain["strikes"] and built == 2                          # index spot + the strike window
    assert len(kite.quote_calls) == built                           # old code: a third /quote call for the read
    assert sorted(got["quotes"]) == sorted(atm) and got["pending"] == [] and got["missing"] == []
    leg = got["quotes"]["NIFTY26O0624000CE"]
    assert leg["feed"] == chain_mod.FEED_REST and leg["timestamp"] and leg["leg"] and leg["depth"]["buy"]


def test_a_contract_outside_the_chain_window_is_still_fetched_once(monkeypatch):
    kite, data = _data(monkeypatch)

    async def run():
        await data.option_chain("NIFTY", recorded=True)
        before = len(kite.quote_calls)
        await data.option_quotes(["NIFTY26O0621500PE"], wait=5.0)   # 25 strikes below the ATM: outside the window
        return before

    before = asyncio.run(run())
    assert len(kite.quote_calls) == before + 1 and kite.quote_calls[-1] == ["NFO:NIFTY26O0621500PE"]


def test_one_scan_of_the_nfo_list_serves_the_chain_and_the_option_index(monkeypatch):
    kite, data = _data(monkeypatch)

    async def run():
        await data.contracts("NIFTY")
        first = data._opt_index
        index = await data._option_index()
        return first, index

    first, index = asyncio.run(run())
    assert index is first and len(index) == len(kite.rows) and data._roots_src is kite.rows
