"""T-4124 / T-4125 / T-4126: the backtest engine defects of the quant study of 20 Nov 2026 (v2 archive
research-docs/2026-11-20-backtest-quant.md). Fixed SIMULATED bars and rows, the repository's config, no Kite, no clock.

T-4124: every MODELLED signal was stored twice (5-minute and 1-minute bars, 22,994 second rows). One bar basis per run,
one row per signal (``engine_signal_id`` on every MODELLED row), and the model-error reader pairs across bar bases.
T-4125: sub-tick premiums (0.16 entry, 0.15 stop) gave -11 R stop fills, and 14 trades had risk <= 0 (a market fill at or
under the stop). Premiums are priced on the contract tick; such trades are never booked.
T-4126: a multi-session trade booked all its P&L on its entry day. Its P&L goes to the day it is marked or exited, and a
stop gapped through at the open fills at the open (shared.session decides the session of an instant).
"""
from __future__ import annotations

from datetime import date, datetime, time, timedelta

import pytest

from backtest.core import MODELLED, REAL_OPTION, engine, load_config
from backtest.core import data as bt_data
from backtest.core import model_health, stats
from option_charges import load_costs
from shared.contracts.bar import Bar
from shared.contracts.option_contract import Contract
from shared.session import IST

COSTS = load_costs()
LABELLING = {"ambiguous_bar_rule": "stop_first"}
THU, FRI, SAT, MON = date(2026, 9, 3), date(2026, 9, 4), date(2026, 9, 5), date(2026, 9, 7)   # verified 2026 calendar


def at(d: date, hh: int, mm: int) -> datetime:
    return datetime.combine(d, time(hh, mm), IST)


# ── T-4124: one row per signal ────────────────────────────────────────────────────────────────────────────────

def test_the_committed_config_replays_the_modelled_layer_on_one_bar_basis():
    assert load_config()["engine"]["underlying_intervals"] == ["5minute"]


def test_a_run_refuses_two_modelled_bar_bases(tmp_path):
    with pytest.raises(ValueError, match="one bar basis"):
        engine.run(load_config(), tmp_path, symbols=["NIFTY"], intervals=["5minute", "minute"], layers=[MODELLED])


def test_a_signal_stored_twice_fails_closed_and_distinct_signals_pass():
    row = {"layer": MODELLED, "symbol": "ADANIPOWER", "engine_signal_id": "abc", "interval": "5minute"}
    engine.one_row_per_signal([row, {**row, "engine_signal_id": "def"}, {**row, "layer": REAL_OPTION}])
    with pytest.raises(ValueError, match="stored twice"):
        engine.one_row_per_signal([row, {**row, "interval": "minute"}])


def test_every_trial_row_gets_a_stable_signal_id():
    a = engine.trial_signal_id("TRIAL_NIFTY_ORB60", "NIFTY", "PE", at(FRI, 10, 15))
    assert a == engine.trial_signal_id("TRIAL_NIFTY_ORB60", "NIFTY", "PE", at(FRI, 10, 15))
    assert a != engine.trial_signal_id("TRIAL_NIFTY_ORB60", "NIFTY", "CE", at(FRI, 10, 15))
    assert a != engine.trial_signal_id("TRIAL_NIFTY_ORB60", "NIFTY", "PE", at(MON, 10, 15))


def test_model_error_pairs_the_5_minute_modelled_row_with_the_real_1_minute_row():
    entry = {"symbol": "NIFTY", "family": "TRIAL_NIFTY_ORB60", "side": "PE", "session": FRI.isoformat(),
             "entry_at": at(FRI, 10, 15).isoformat(), "outcome": "STOP_FIRST", "strike": 25000.0}
    rows = [{**entry, "layer": MODELLED, "interval": "5minute", "net_rupees": -900.0},
            {**entry, "layer": REAL_OPTION, "interval": "minute", "net_rupees": -1000.0}]
    out = model_health.model_error(rows)
    assert out["pairs"] == 1 and out["detail"][0]["error"] == 100.0
    assert out["detail"][0]["interval"] == "5minute"


# ── T-4125: tick prices and the booking floor ─────────────────────────────────────────────────────────────────

def contract(tick: float | None, strike: float = 3.95, side: str = "PE") -> Contract:
    return Contract("ADANIPOWER 25SEP26 3.95 PE~MODEL", 1, "ADANIPOWER", date(2026, 9, 29), strike, side, 20000,
                    tick_size=tick)


def test_modelled_premiums_are_priced_on_the_contract_tick():
    bars = [Bar(at(FRI, 13, 40), 4.21, 4.23, 4.17, 4.19, 1000), Bar(at(FRI, 13, 45), 4.19, 4.2, 4.1, 4.12, 1000)]
    priced = engine.premium_bars(bars, contract(0.05), 0.6, 0.055, 5)
    for b in priced:
        for v in (b.open, b.high, b.low, b.close):
            assert abs(v / 0.05 - round(v / 0.05)) < 1e-9, v
    two_dec = engine.premium_bars(bars, contract(None), 0.6, 0.055, 5)   # a contract without a tick: 2 decimals
    assert any(abs(v / 0.05 - round(v / 0.05)) > 1e-6 for b in two_dec for v in (b.open, b.close))


def test_the_modelled_chain_takes_the_master_tick_or_the_nse_fallback():
    listed = [Contract("ADANIPOWER26SEP4PE", 2, "ADANIPOWER", date(2026, 9, 29), 4.0, "PE", 20000, tick_size=0.01),
              Contract("ADANIPOWER26SEP8PE", 3, "ADANIPOWER", date(2026, 9, 29), 8.0, "PE", 20000, tick_size=0.05)]
    assert engine.option_tick(FRI, 4.2, listed) == (0.01, engine.MASTER_TICK)
    assert engine.option_tick(FRI, 4.2, lambda: []) == (0.05, engine.FALLBACK_TICK)
    chain = engine.modelled_contracts("ADANIPOWER", FRI, 4.2, 0.1, {"strikes_each_side": 1},
                                      lambda expiry: (20000, "DATED_LOT"), 0.05)
    assert chain and {c.tick_size for c in chain} == {0.05}


def test_the_catalogue_reader_keeps_the_master_tick():
    rows = [{"tradingsymbol": "X26SEP100CE", "instrument_token": 9, "name": "X", "expiry": "2026-09-29",
             "strike": 100.0, "option_type": "CE", "lot_size": 500, "tick_size": 0.05},
            {"tradingsymbol": "X26SEP110CE", "instrument_token": 10, "name": "X", "expiry": "2026-09-29",
             "strike": 110.0, "option_type": "CE", "lot_size": 500}]
    got = bt_data._group_contracts(rows)["X"]
    assert [c.tick_size for c in got] == [0.05, None]


BOOKING = {"min_entry_premium_ticks": 20}


def row(**over) -> dict:
    base = {"layer": MODELLED, "entry": 2.0, "stop": 1.6, "risk_rupees": 8000.0, "net_rupees": -8100.0,
            "entry_at": at(FRI, 13, 45).isoformat(), "family": "INTRADAY_44EMA_PULLBACK"}
    return {**base, **over}


@pytest.mark.parametrize("bad", [
    {"entry": 0.13, "stop": 0.15, "risk_rupees": -400.0},     # ADANIPOWER 23 May 2018: the fill opened under the stop
    {"entry": 0.15, "stop": 0.15, "risk_rupees": 0.0},        # IDEA 1 Nov 2022: the fill at the stop
    {"risk_rupees": None},                                    # a labelled trade without a risk figure
])
def test_a_trade_without_risk_to_its_stop_is_never_booked(bad):
    assert engine.booking_refusal(row(**bad), BOOKING)[0] == engine.NON_POSITIVE_RISK


def test_an_option_entry_under_the_tick_floor_is_never_booked_and_a_stock_trade_is_not_judged_on_it():
    assert engine.booking_refusal(row(entry=0.95, stop=0.8), BOOKING, 0.05)[0] == engine.PREMIUM_BELOW_MINIMUM
    assert engine.booking_refusal(row(entry=1.0, stop=0.8), BOOKING, 0.05) is None          # exactly 20 ticks
    assert engine.booking_refusal(row(entry=0.25, stop=0.2), BOOKING, 0.01) is None         # 25 ticks of 0.01
    assert engine.booking_refusal(row(layer=REAL_OPTION, entry=0.6), BOOKING, None)[0] == engine.PREMIUM_BELOW_MINIMUM
    assert engine.booking_refusal(row(layer="EQUITY", entry=0.6, stop=0.5), BOOKING) is None
    assert engine.booking_refusal(row(entry=0.6, stop=0.5), {}) is None                      # no floor configured


def test_a_refused_trade_is_a_rejected_candidate_with_its_row_never_a_trade():
    trades, rejected = [], []
    bad = row(entry=0.13, stop=0.15, risk_rupees=-400.0)
    assert not engine.book(trades, bad, BOOKING, 0.05, rejected, MODELLED, "5minute", "ADANIPOWER",
                           {"family": "INTRADAY_44EMA_PULLBACK", "side": "PE"})
    assert trades == [] and rejected[0]["reason_code"] == engine.NON_POSITIVE_RISK
    assert rejected[0]["counterfactual"] is bad and rejected[0]["session"] == FRI.isoformat()
    assert engine.book(trades, row(), BOOKING, 0.05, rejected, MODELLED, "5minute", "ADANIPOWER", {}) and len(trades) == 1


def test_the_committed_booking_floor_is_registered():
    assert load_config()["engine"]["booking"] == {"min_entry_premium_ticks": 20}


# ── T-4126: daily P&L by the day it is marked or exited; a gap through the stop fills at the open ─────────────

def weekend_gap_bars() -> list[Bar]:
    """A Flash buy entered Thursday 14:15, marked at Thursday's and Friday's close, gapping through its 95 stop at
    Monday's open (80)."""
    return [Bar(at(THU, 14, 0), 100, 100.5, 99.5, 100, 1), Bar(at(THU, 14, 15), 100, 101, 99.8, 100.5, 1),
            Bar(at(THU, 15, 15), 100.5, 102, 100.2, 101, 1), Bar(at(FRI, 9, 15), 101, 103, 100.5, 102.5, 1),
            Bar(at(FRI, 15, 15), 102.5, 103, 97, 98, 1), Bar(at(MON, 9, 15), 80, 82, 79, 81, 1),
            Bar(at(MON, 9, 30), 81, 82, 80, 81, 1)]


def test_a_stop_gapped_through_over_the_weekend_fills_at_the_monday_open():
    """Regression lock: the labeller already filled a gap at the open (``outcomes.label_option_trade``: min(stop, open)
    on a bar after the entry); the PULLBACK -12.6 R row of the study is HEGAM 7 Sep 2026, whose stored 5-minute bars
    fall from 725 to 260 over a weekend (an unadjusted corporate action, ticketed separately), filled at that open."""
    out = engine.label_equity("BUY", 100.0, 95.0, 110.0, 10, weekend_gap_bars(), at(THU, 14, 0), COSTS, LABELLING, 15)
    assert out["entry"] == 100 and out["exit_reason"] == "STOP"
    assert out["exit_price"] == 80 and out["first_touch_at"] == at(MON, 9, 15).isoformat()


def test_a_multi_session_trade_books_each_day_its_mark_and_the_gap_on_the_monday():
    bars = weekend_gap_bars()
    out = engine.label_equity("BUY", 100.0, 95.0, 110.0, 10, bars, at(THU, 14, 0), COSTS, LABELLING, 15)
    exit_session, days = engine.daily_pnl(bars, out["entry"], out["exit_price"], out["first_touch_at"], 10, 1,
                                          out["net_rupees"])
    assert exit_session == MON.isoformat()
    assert [d["session"] for d in days] == [THU.isoformat(), FRI.isoformat(), MON.isoformat()]
    assert days[0]["rupees"] == 10.0          # 100 -> Thursday close 101
    assert days[1]["rupees"] == -30.0         # 101 -> Friday close 98
    assert days[2]["rupees"] == round(out["net_rupees"] - 10.0 + 30.0, 2)   # 98 -> the 80 open, and the costs
    assert round(sum(d["rupees"] for d in days), 2) == out["net_rupees"]


def test_a_short_is_marked_with_its_own_sign_and_a_same_day_trade_has_one_day():
    bars = [Bar(at(THU, 14, 0), 100, 100, 99, 99.5, 1), Bar(at(THU, 15, 15), 99.5, 99.6, 97, 97.5, 1),
            Bar(at(FRI, 9, 15), 97.5, 98, 96, 96.5, 1)]
    _, days = engine.daily_pnl(bars, 100.0, 96.5, at(FRI, 9, 15), 10, -1, 30.0)
    assert days == [{"session": THU.isoformat(), "rupees": 25.0}, {"session": FRI.isoformat(), "rupees": 5.0}]
    _, one = engine.daily_pnl(bars[:2], 100.0, 97.5, at(THU, 15, 15), 10, -1, 20.0)
    assert one == [{"session": THU.isoformat(), "rupees": 20.0}]
    assert engine.daily_pnl(bars, 100.0, None, None, 10, 1, None) == (None, [])


def test_the_session_of_an_instant_comes_from_the_session_owner():
    assert engine.session_day(at(SAT, 10, 0)) == FRI        # a weekend instant belongs to Friday's session
    assert engine.session_day(at(MON, 9, 15)) == MON


def test_the_worst_day_is_the_day_the_loss_was_marked_not_the_entry_day():
    common = {"layer": "EQUITY", "interval": "15minute", "family": "PULLBACK", "side": "BUY", "outcome": "STOP_FIRST",
              "horizon_complete": True, "time_to_t1_minutes": None}
    held = {**common, "session": THU.isoformat(), "entry_at": at(THU, 14, 0).isoformat(), "net_rupees": -200.0,
            "exit_session": MON.isoformat(),
            "daily_pnl": [{"session": THU.isoformat(), "rupees": 10.0}, {"session": FRI.isoformat(), "rupees": -30.0},
                          {"session": MON.isoformat(), "rupees": -180.0}]}
    other = {**common, "session": FRI.isoformat(), "entry_at": at(FRI, 10, 0).isoformat(), "net_rupees": -50.0,
             "exit_session": FRI.isoformat(), "daily_pnl": [{"session": FRI.isoformat(), "rupees": -50.0}]}
    out = stats.summarise([held, other])
    assert out["worst_day"] == MON.isoformat() and out["worst_day_rupees"] == -180.0
    assert stats.day_rupees({"session": THU.isoformat(), "net_rupees": -5.0}) == [(THU.isoformat(), -5.0)]
