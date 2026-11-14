"""T-3597: every remaining expiry-time caller passes whether the contract is an index or a stock option (from its
underlying, shared.contracts.kite_names.option_is_index) and shared.session.option_expiry_at has no index=True default.

A test schedule whose 7 Dec 2026 era states a stock option instant of 15:45 (the index one stays 15:30) tells the two
apart; on the old code each caller took the index instant (and the ``index=`` keywords below did not exist)."""
from __future__ import annotations

from datetime import date, datetime, time

import pytest

import shared.session
from shared.contracts import kite_names, option_facts as of, strategy_math as sm
from shared.session import IST

EXPIRY = date(2026, 12, 29)                      # a Tuesday in NSE-CAS-2026-12
NOW = datetime(2026, 11, 16, 10, 0, tzinfo=IST)
FIFTEEN_MIN_YEARS = 15 * 60 / (365 * 86400)
STOCK, INDEX = datetime(2026, 12, 29, 15, 45, tzinfo=IST), datetime(2026, 12, 29, 15, 30, tzinfo=IST)


@pytest.fixture
def sched(monkeypatch):
    """The real schedule with the last era's stock instant set to 15:45, as the one ``shared.session.load``."""
    path = shared.session.DEFAULT_PATH
    key = 'stock_option_expiry_instant: "15:30"'
    head, _, tail = path.read_text(encoding="utf-8").rpartition(key)
    s = shared.session.parse_schedule(head + 'stock_option_expiry_instant: "15:45"' + tail,
                                      path.parent / "market_calendar.json", str(path))
    assert s.option_expiry_instant(EXPIRY, index=False) == time(15, 45)
    assert s.option_expiry_instant(EXPIRY, index=True) == time(15, 30)
    monkeypatch.setattr(shared.session, "load", lambda *a, **k: s)
    return s


def test_no_default_a_caller_must_choose(sched):
    with pytest.raises(TypeError):
        shared.session.option_expiry_at(EXPIRY)            # noqa: the keyword is required now
    with pytest.raises(shared.session.ScheduleError):
        shared.session.option_expiry_at(EXPIRY, index=None)
    assert shared.session.option_expiry_at(EXPIRY, index=False) == STOCK


def test_option_is_index_from_the_underlying_or_the_tradingsymbol():
    assert kite_names.option_is_index("NIFTY 50") is True and kite_names.option_is_index("RELIANCE") is False
    assert kite_names.option_is_index(None, "BANKNIFTY26DEC52000CE") is True
    assert kite_names.option_is_index(None, "RELIANCE26DEC1500CE") is False
    assert kite_names.option_is_index(None, None) is None


def test_option_facts_years_and_trading_minutes(sched):
    assert (of.years_between(NOW, EXPIRY, sched, index=False) - of.years_between(NOW, EXPIRY, sched, index=True)
            == pytest.approx(FIFTEEN_MIN_YEARS))
    start, end = datetime(2026, 12, 29, 9, 15, tzinfo=IST), datetime(2026, 12, 29, 16, 0, tzinfo=IST)
    closed = sched.closed_days()
    assert of.trading_minutes(start, end, closed, sched, index=True) == 375
    assert of.trading_minutes(start, end, closed, sched, index=False) == 390
    assert of.trading_minutes(start, end, closed, sched, index=None) is None


def test_time_facts_without_an_underlying_has_no_theta(sched):
    cfg = of.load_config()
    facts = of.time_facts(expiry=EXPIRY, now=NOW, cfg=cfg, product="NRML", strike=1500.0, side="CE", spot=1500.0,
                          iv_pct=25.0, lot=500, schedule=sched)
    assert "underlying unknown" in facts["unavailable"]["theta"]
    known = of.time_facts(expiry=EXPIRY, now=NOW, cfg=cfg, product="NRML", strike=1500.0, side="CE", spot=1500.0,
                          iv_pct=25.0, lot=500, schedule=sched, underlying="RELIANCE")
    assert known["theta_per_day_points"] is not None


def test_strategy_math_years_and_mark(sched):
    assert (sm.years_left(NOW, EXPIRY, sched, index=False) - sm.years_left(NOW, EXPIRY, sched, index=True)
            == pytest.approx(FIFTEEN_MIN_YEARS))
    legs = [sm.Leg("CE", "BUY", 40.0, lot_size=500, strike=1500.0, expiry=EXPIRY, iv=0.25)]
    under = sm.Quote(1500.0, NOW)
    stock = sm.mark(legs, under, NOW, index=False, rate=0.055, dividend_yield=0.0, schedule=sched)["legs"][0]
    index = sm.mark(legs, under, NOW, index=True, rate=0.055, dividend_yield=0.0, schedule=sched)["legs"][0]
    assert stock["years"] - index["years"] == pytest.approx(FIFTEEN_MIN_YEARS)


def test_trades_strategy_expiry_instant(sched):
    from trades.strategies import expiry_instant
    leg = {"instrument_type": "OPTION", "expiry": EXPIRY.isoformat()}
    assert expiry_instant([{**leg, "underlying": "RELIANCE"}], sched) == STOCK
    assert expiry_instant([{**leg, "underlying": "NIFTY"}], sched) == INDEX
    assert expiry_instant([leg], sched) is None            # underlying unknown: no expiry instant, never guessed


def test_confirmation_option_facts(sched):
    from ideas.ideas.confirmation import Inputs, _option_facts
    c = {"expiry": EXPIRY.isoformat(), "strike": 1500, "option_type": "CE"}
    years = {u: _option_facts(None, Inputs(direction=1, at=NOW, bars=[], contract={**c, "underlying": u}))["years"]
             for u in ("RELIANCE", "NIFTY")}
    assert years["RELIANCE"] - years["NIFTY"] == pytest.approx(FIFTEEN_MIN_YEARS)
    assert _option_facts(None, Inputs(direction=1, at=NOW, bars=[], contract=c)) is None


def test_backtest_multileg_and_contract_selection(sched):
    from backtest.tools import contract_selection_rules as cs
    from shared.contracts import strike_rules
    assert strike_rules.years_to_expiry(NOW, EXPIRY, "RELIANCE") - strike_rules.years_to_expiry(NOW, EXPIRY, "NIFTY") == pytest.approx(FIFTEEN_MIN_YEARS)
    assert cs._years(NOW, EXPIRY, False) - cs._years(NOW, EXPIRY, True) == pytest.approx(FIFTEEN_MIN_YEARS)


def test_backtest_studies(sched):
    from backtest.tools import owner_method_study as om, target_exit_study as te
    assert om.root_expiry_at(EXPIRY, "RELIANCE") == STOCK and om.root_expiry_at(EXPIRY, "NIFTY") == INDEX
    te._expiry_at.cache_clear()
    try:
        assert te._expiry_at(EXPIRY, False) == STOCK and te._expiry_at(EXPIRY, True) == INDEX
    finally:
        te._expiry_at.cache_clear()


def test_selection_features_iv_reads_the_stock_instant(sched):
    from backtest.selection.features import Signal, option_features
    from shared.contracts.bar import Bar
    bar = Bar(NOW, 40.0, 40.0, 40.0, 40.0, 0.0)

    def iv(symbol):
        sig = Signal("i", symbol, "f", NOW.date(), NOW, 1, 1500.0, 1490.0, None,
                     contract={"expiry": EXPIRY.isoformat(), "strike": 1500, "option_type": "CE"})
        return option_features(sig, [bar], 1500.0, {"features": {"risk_free_rate": 0.055}})["option_iv"]
    assert iv("RELIANCE") < iv("NIFTY 50")               # more time left for the same premium: a lower IV


def test_market_events_expiry_time(sched):
    from market_events.sources import _expiry_hhmm, kite_expiry_events
    assert _expiry_hhmm(EXPIRY.isoformat(), index=False) == "15:45"
    assert _expiry_hhmm(EXPIRY.isoformat(), index=True) == "15:30"
    rows = [{"name": n, "expiry": EXPIRY.isoformat()} for n in ("NIFTY", "RELIANCE")]
    events = kite_expiry_events({"fetched_at": NOW.isoformat(), "rows": rows}, ["NIFTY", "RELIANCE"],
                                source_url="https://api.kite.trade/instruments", fetched_at=NOW)
    assert {e["symbol"]: e["time"] for e in events} == {"NIFTY": "15:30", "RELIANCE": "15:45"}


def test_ask_contract_greeks_need_the_underlying(sched):
    from ideas import ask_contract
    cfg = of.load_config()
    args = dict(spot=1500.0, strike=1500.0, side="CE", last=40.0, expiry=EXPIRY, now=NOW, cfg=cfg)
    stock, index = ask_contract.greeks(**args, underlying="RELIANCE"), ask_contract.greeks(**args, underlying="NIFTY")
    assert stock["years"] - index["years"] == pytest.approx(FIFTEEN_MIN_YEARS)
    assert ask_contract.greeks(**args, underlying=None) == {}


def test_trades_at_open_leg_without_underlying_says_why(sched):
    from trades.at_open import leg_change
    view = {"kind": "OPTION", "status": "OPEN", "quantity": 500, "side": "BUY", "underlying_ltp": 1500.0,
            "strike": 1500.0, "option_type": "CE", "expiry": EXPIRY.isoformat(), "ltp": 40.0}
    rupees, why = leg_change(view, 1.0, NOW, 0.055, 0.25)
    assert rupees is None and "underlying unknown" in why
    assert leg_change({**view, "underlying": "RELIANCE"}, 1.0, NOW, 0.055, 0.25)[0] is not None
