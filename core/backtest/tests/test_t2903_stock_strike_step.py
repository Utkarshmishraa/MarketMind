"""T-2903: a stock's MODELLED strike grid used a 1 %-of-spot step (CONFIGURED_FALLBACK_PERCENT_OF_SPOT) although NSE lists
each stock at its own strike interval. Now the interval of the strikes listed around the opening spot in the NFO
catalogue snapshot in force at that session's open is used (NFO_CATALOGUE_STRIKE_INTERVAL), never a later snapshot;
before the first snapshot the labelled fallback stays. An index with a dated ``strike_steps`` row keeps that row.
Fixture contracts; no clock, no network."""
from __future__ import annotations

from datetime import date
from types import SimpleNamespace

from backtest.core import engine
from shared.contracts.option_contract import Contract

SESSION = date(2026, 10, 20)
MODEL = {"fallback_strike_step_pct": 1.0,
         "strike_steps": {"NIFTY": [{"from": "2000-01-01", "step": 50, "status": "VALIDATED"}]}}


def chain(underlying: str, strikes: list[float], expiry: date = date(2026, 10, 27)) -> list[Contract]:
    return [Contract(f"{underlying}{s:g}{side}", i, underlying, expiry, s, side, 500)
            for i, s in enumerate(strikes) for side in ("CE", "PE")]


def test_a_stock_takes_the_listed_strike_interval_at_that_open():
    listed = chain("PIIND", [3500 + 50 * i for i in range(-8, 9)])   # NSE lists PIIND 50 apart around 3,500
    step, basis = engine.strike_step("PIIND", SESSION, 3500.0, 3510.0, MODEL, listed)
    assert (step, basis) == (50.0, engine.CATALOGUE_STRIKE)
    # old code: 1 % of spot, nice-rounded (35 -> 50 here by chance; 4,200 -> 50 vs a listed 20)
    tight = chain("SUNPHARMA", [1700 + 20 * i for i in range(-8, 9)])
    assert engine.strike_step("SUNPHARMA", SESSION, 1700.0, 1700.0, MODEL, tight) == (20.0, engine.CATALOGUE_STRIKE)
    assert engine.strike_step("SUNPHARMA", SESSION, 1700.0, 1700.0, MODEL)[1] == engine.FALLBACK_STRIKE


def test_the_interval_is_read_around_the_opening_spot_of_the_nearest_live_expiry():
    # wider strikes far from the money (NSE adds them at a wider interval) and an expired chain are not the interval
    strikes = [1000 + 100 * i for i in range(5)] + [1500 + 10 * i for i in range(1, 30)] + [2000 + 100 * i for i in range(5)]
    listed = chain("TEST", strikes) + chain("TEST", [1600 + 50 * i for i in range(5)], expiry=date(2026, 10, 13))
    assert engine.strike_step("TEST", SESSION, 1640.0, 1640.0, MODEL, listed) == (10.0, engine.CATALOGUE_STRIKE)


def test_an_index_row_wins_and_no_snapshot_keeps_the_labelled_fallback():
    listed = chain("NIFTY", [25000 + 100 * i for i in range(-5, 6)])
    assert engine.strike_step("NIFTY", SESSION, 25000.0, 25000.0, MODEL, listed)[0] == 50.0
    assert engine.strike_step("PIIND", SESSION, 3500.0, 3500.0, MODEL, []) == (50.0, engine.FALLBACK_STRIKE)


def test_the_snapshot_is_the_one_in_force_at_the_open():
    asked = []

    class Cache:
        def contracts(self, as_of=None):
            asked.append(as_of)
            return {"PIIND": chain("PIIND", [3400, 3450, 3500])}

    ctx = SimpleNamespace(cache=Cache())
    assert len(engine.listed_at_open(ctx, "PIIND", SESSION)) == 6
    assert engine.listed_at_open(ctx, "OTHER", SESSION) == []
    assert len(asked) == 1 and asked[0].date() == SESSION and asked[0].hour == 9   # the open, read once per session
