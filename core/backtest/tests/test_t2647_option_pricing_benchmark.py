"""T-2647 (mandate W5): the option pricing benchmark (backtest.tools.iv_benchmark) on fixed data, fixed clock.

Before T-2647 the tool measured only the trade return error of all trades together: no moneyness / days-to-expiry /
index-vs-stock split, no snapshot of every recorded contract, no IV gap through the one solver and no check whether
the model's error flips a family's after-cost sign. Each test fails on that tool.
"""
from datetime import date, datetime, time, timedelta

import pytest

from backtest.core import engine, load_config
from backtest.tools import iv_benchmark as ib
from shared.contracts.option_contract import Contract
from shared.session import IST
from shared.contracts.bar import Bar
from shared.contracts.option_facts import bs_price, implied_vol

DAY = date(2026, 10, 6)
EXPIRY = date(2026, 10, 27)
MODEL = {"realised_vol_lookback_sessions": 20, "realised_vol_multiplier": 1.0, "iv_floor": 0.1, "iv_cap": 1.2,
         "sessions_per_year": 252, "iv_model": {"kind": "REALISED_PROXY"}}


def at(hh, mm):
    return datetime.combine(DAY, time(hh, mm), IST)


def _daily(n=40):
    out, day, closes = [], DAY - timedelta(days=n), [1000 * (1.01 if i % 2 else 0.99) for i in range(n)]
    for c in closes:
        out.append(Bar(datetime.combine(day, time(9, 15), IST), c, c, c, c, 1))
        day += timedelta(days=1)
    return out


DAILY = _daily()
SIGMA = engine.realised_vol(DAILY, MODEL)
CALL = Contract("XYZ26OCT1000CE", 1, "XYZ", EXPIRY, 1000.0, "CE", 100)


def _spot(path):
    """1-minute underlying bars from 09:15, one close per minute (open = previous close)."""
    out, prev = [], path[0]
    for i, c in enumerate(path):
        ts = at(9, 15) + timedelta(minutes=i)
        out.append(Bar(ts, prev, max(prev, c), min(prev, c), c, 1000))
        prev = c
    return out


def _model(spot, contract=CALL, scale=1.0):
    return engine.premium_bars(spot, contract, SIGMA * scale, 0.065, 1)


class _Cache:
    def __init__(self, spot, options):
        self.spot, self.options = spot, options   # options: {Contract: [Bar]}

    def captured_contracts(self):
        return {"XYZ": list(self.options)}

    def option_minutes(self, symbol):
        return next(v for c, v in self.options.items() if c.tradingsymbol == symbol)

    def bars(self, kind, name):
        return self.spot if name == "XYZ" else []

    def daily(self, name):
        return DAILY if name == "XYZ" else []


def _ctx(cache):
    ctx = engine.Context(load_config(), cache)
    ctx.model, ctx.rate = MODEL, 0.065
    return ctx


def test_moneyness_is_signed_out_of_the_money_for_both_sides_and_bucketed():
    assert ib.moneyness(1000, 1050, "CE") > 0 and ib.moneyness(1000, 950, "PE") > 0     # both OTM
    assert ib.moneyness(1000, 950, "CE") < 0 and ib.moneyness(1000, 1050, "PE") < 0     # both ITM
    assert ib.moneyness_bucket(0.0) == "ATM" and ib.moneyness_bucket(0.03) == "OTM"
    assert ib.moneyness_bucket(0.2) == "DEEP_OTM" and ib.moneyness_bucket(-0.03) == "ITM"
    assert ib.dte_bucket(DAY, DAY) == "0" and ib.dte_bucket(DAY, EXPIRY) == "14-29"
    assert ib.dte_bucket(DAY, DAY + timedelta(days=45)) == "30+"
    config = {"fetch": {"index_symbols": {"NIFTY": "NIFTY 50"}}}
    assert ib.kind_of("NIFTY", config) == "INDEX" and ib.kind_of("XYZ", config) == "STOCK"


def test_a_market_priced_at_the_model_iv_has_no_level_error_and_no_iv_gap():
    spot = _spot([1000 + (i % 7) for i in range(300)])     # 09:15 .. 14:14: covers 09:30 .. 13:30
    recorded = _model(spot)
    got = ib.snapshot_benchmark(_ctx(_Cache(spot, {CALL: recorded})))
    cell = got["level_error"]["new|STOCK|m=ATM"]
    assert cell["n"] == 5 and cell["median_abs"] == pytest.approx(0, abs=2e-3)          # 0.01 rupee rounding only
    assert got["iv_gap_vol_points"]["new|dte=14-29"]["median_abs"] == pytest.approx(0, abs=0.2)


def test_a_market_priced_at_a_higher_iv_shows_the_model_cheap_by_moneyness():
    spot = _spot([1000.0] * 300)
    otm = Contract("XYZ26OCT1100CE", 2, "XYZ", EXPIRY, 1100.0, "CE", 100)
    rich = {c: _model(spot, c, scale=1.5) for c in (CALL, otm)}   # the market's IV is 1.5 x the model's
    got = ib.snapshot_benchmark(_ctx(_Cache(spot, rich)))
    atm, far = got["level_error"]["new|m=ATM"], got["level_error"]["new|m=DEEP_OTM"]
    assert atm["median"] < -0.2 and far["median"] < atm["median"]           # cheaper, and more so out of the money
    years = ib._years(CALL, at(9, 30))
    observed = implied_vol(rich[CALL][15].close, 1000.0, 1000.0, years, 0.065, "CE")
    assert observed == pytest.approx(1.5 * SIGMA, rel=1e-3)                 # the one solver reads the market IV back
    assert got["iv_gap_vol_points"]["new|m=ATM"]["median"] == pytest.approx(-50 * SIGMA, abs=0.2)


def test_a_bar_that_did_not_trade_or_is_below_the_minimum_premium_is_not_a_point():
    spot = _spot([1000.0] * 300)
    quiet = [Bar(b.ts, b.open, b.high, b.low, b.close, 0) for b in _model(spot)]
    got = ib.snapshot_benchmark(_ctx(_Cache(spot, {CALL: quiet})))
    assert got["points"] == 0 and got["skipped"]["not traded or below the minimum premium"] == 5


def _row(ctx, recorded, entry_at, planned, stop, t1, family="INTRADAY_BREAKOUT"):
    label = engine._trade(engine.REAL_OPTION, "minute", "XYZ", family, "CE", DAY, entry_at, planned, stop, [t1], CALL,
                          recorded, 1, ctx.costs, ctx.labelling, ctx.lots, {}, entry_order=engine.MARKET)
    return {**label, "layer": engine.REAL_OPTION, "symbol": "XYZ", "family": family, "side": "CE",
            "session": DAY.isoformat(), "entry_at": entry_at.isoformat(), "planned_entry": planned,
            "expiry": EXPIRY.isoformat(), "strike": 1000.0}


def test_the_model_on_the_recorded_market_reproduces_the_trade_and_does_not_flip():
    spot = _spot([1000 + i * 0.5 for i in range(200)])
    recorded = _model(spot)
    ctx = _ctx(_Cache(spot, {CALL: recorded}))
    entry = recorded[30].close
    row = _row(ctx, recorded, at(9, 45), entry, entry * 0.8, entry * 1.3)
    got = ib.flip_one(ctx, row, ib._Underlying(ctx, "XYZ"), recorded)
    assert got["reproduced"] and got["order"] == engine.MARKET
    assert got["model"]["net_rupees"] == pytest.approx(got["recorded"]["net_rupees"], abs=2)
    assert got["model"]["outcome"] == got["recorded"]["outcome"] == "T1_BEFORE_STOP"


def test_an_iv_spike_the_model_cannot_see_flips_the_family_sign():
    # the underlying is flat; the recorded premium rises 40 % (an IV spike): the trade wins on the recorded bars,
    # while the model (constant IV, flat underlying) only decays: a loss after costs. The family's sign flips.
    spot = _spot([1000.0] * 200)
    base = _model(spot)
    recorded = [Bar(b.ts, b.open * f, b.high * f, b.low * f, b.close * f, 500)
                for i, b in enumerate(base) for f in [1 + 0.4 * max(0, i - 30) / 100]]
    ctx = _ctx(_Cache(spot, {CALL: recorded}))
    entry = recorded[30].close
    row = _row(ctx, recorded, at(9, 45), entry, entry * 0.8, entry * 1.3)
    assert row["net_rupees"] > 0
    got = ib.flip_benchmark([row], ctx)
    cell = got["groups"]["INTRADAY_BREAKOUT"]
    assert got["trades"] == 1 and got["reproduced"] == 1
    assert cell["recorded_net_rupees"] > 0 > cell["model"]["net_rupees"]
    assert cell["model"]["sign_flip"] is True and cell["model"]["same_outcome_share"] == 0.0
    assert set(got["groups"]) == {"ALL", "INTRADAY_BREAKOUT", "INTRADAY_BREAKOUT|STOCK", "STOCK"}
    assert "SIGN FLIP" in ib.text_report({"flip": got})


def test_the_iv_sensitivity_runs_the_model_at_scaled_iv():
    vol = engine.IvPath(0.3, 1000.0, 2.0, 0.1, 1.2)
    scaled = ib._scaled(vol, 1.2)
    assert scaled.sigma0 == pytest.approx(0.36) and scaled(1000.0) == pytest.approx(0.36)
    assert ib._scaled(0.25, 0.8) == pytest.approx(0.2)
    assert bs_price(1000, 1000, 0.05, 0.36, 0.065, "CE") > bs_price(1000, 1000, 0.05, 0.3, 0.065, "CE")
