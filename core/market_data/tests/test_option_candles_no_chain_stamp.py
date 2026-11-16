"""/option-candles answered 500 before the pre-open (live Mon 16 Nov 2026, 06:44 and 07:15 IST):
``TypeError: fromisoformat: argument must be str`` at chain.option_candles. Root cause: a chain built before any quote
carried a Kite stamp has ``timestamp`` None, and option_candles parsed it unguarded. Now the candle window comes from
``option_candle_window``: the chain's stamp, else the clock and shared.session (before the open, or on a day with no
session, the previous session). SIMULATED Kite, fixed clocks; fails on the old code.
"""
import asyncio
from datetime import date, datetime
from types import SimpleNamespace

import shared.session
from market_data import chain as chain_mod
from market_data.chain import IST, InsightData, option_candle_window

PRE_OPEN = datetime(2026, 11, 16, 7, 15, tzinfo=IST)    # Mon 16 Nov, the live failure
FRI = date(2026, 11, 13)                                 # the previous session


def _naive(dt):
    return dt.replace(tzinfo=None)


def test_no_stamp_before_open_reads_the_previous_session():
    start, end = option_candle_window(None, PRE_OPEN)
    assert start == _naive(shared.session.fetch_start(FRI))
    assert end == _naive(shared.session.fetch_end(FRI))


def test_no_stamp_on_a_weekend_reads_the_previous_session():
    start, end = option_candle_window(None, datetime(2026, 11, 15, 12, 0, tzinfo=IST))   # Sunday
    assert start.date() == FRI and end == _naive(shared.session.fetch_end(FRI))


def test_in_session_stamp_is_kept():
    stamp = datetime(2026, 11, 16, 10, 30, tzinfo=IST)
    start, end = option_candle_window(stamp.isoformat(), PRE_OPEN)
    assert start == _naive(shared.session.fetch_start(date(2026, 11, 16)))
    assert end == _naive(stamp)


class _Clock(datetime):
    @classmethod
    def now(cls, tz=None):
        return PRE_OPEN


def test_option_candles_answers_with_a_chain_without_stamp(monkeypatch):
    monkeypatch.setattr(chain_mod, "datetime", _Clock)
    asked = {}

    async def option_chain(symbol):
        return {"atm_strike": 24000.0, "expiry": "2026-11-17", "timestamp": None, "source": "KITE_CLOSED"}

    async def contracts(symbol):
        return [], [{"expiry": "2026-11-17", "strike": "24000", "instrument_type": "CE",
                     "instrument_token": 7, "tradingsymbol": "NIFTY25NOV24000CE"}]

    async def historical(token, interval, start, end, oi=False):
        asked.update(start=start, end=end)
        return [["2026-11-13T15:25:00+0530", 100, 110, 95, 105, 1000, 50]]

    fake = SimpleNamespace(option_chain=option_chain, contracts=contracts, kite=SimpleNamespace(historical=historical))
    body = asyncio.run(InsightData.option_candles(fake, "NIFTY", None, "CE"))
    assert body["success"] and body["data"]["candles"][0]["close"] == 105
    assert asked["start"].date() == FRI and asked["end"].date() == FRI
