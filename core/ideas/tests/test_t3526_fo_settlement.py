"""T-3526: stock-option expiry and settlement facts (shared/contracts/fo_settlement.py) on fixed dates.

Calendar: the verified 2026 NSE list (Tue 24 Nov 2026 a holiday, so the November monthly expiry is Mon 23 Nov).
E-n = trading sessions after the day, the expiry day counted (shared.session.trading_sessions_to_expiry).
"""
from __future__ import annotations

from datetime import date

import pytest

from shared.contracts import fo_settlement as fs

EXPIRY = date(2026, 11, 23)   # NSE stock monthly, November 2026 (last Tuesday 24 Nov is a holiday)


def facts():
    return fs.load_facts()


def test_the_facts_file_has_every_dated_rule():
    f = facts()
    assert f["expiry_days"]["NSE"][0]["stock_monthly"] == "LAST_TUESDAY"
    assert f["expiry_days"]["BSE"][0]["stock_monthly"] == "LAST_THURSDAY"
    assert f["physical_settlement"][0]["window_sessions"] == 4
    # T-3544: the NSE Clearing implementation dates (NCL/CMPT/72906: 4 May 2026; NCL/CMPT/65314: 1 Feb 2025), and the
    # delivery-margin percentages from the day NCL/CMPT/43262 applies them (24 Jan 2020)
    assert f["calendar_spread_no_benefit_on_expiry_day"]["stock"]["effective_from"] == "2026-05-04"
    assert f["calendar_spread_no_benefit_on_expiry_day"]["index"]["effective_from"] == "2025-02-01"
    assert f["physical_settlement"][0]["effective_from"] == "2020-01-24"


def test_scheduled_monthly_expiry_moves_off_a_holiday_and_follows_the_exchange():
    assert fs.scheduled_monthly_expiry("NSE", "stock_monthly", 2026, 11) == date(2026, 11, 23)
    assert fs.scheduled_monthly_expiry("NSE", "index_monthly", 2026, 10) == date(2026, 10, 27)
    assert fs.scheduled_monthly_expiry("BSE", "stock_monthly", 2026, 11) == date(2026, 11, 26)
    # before the first dated row (Sep 2025) no rule is known: never today's rule back-dated
    assert fs.scheduled_monthly_expiry("NSE", "stock_monthly", 2025, 6) is None


def test_moneyness_itm_atm_otm():
    assert fs.moneyness("CE", 1500, 1520)["state"] == "ITM"
    assert fs.moneyness("PE", 1500, 1520) == {"state": "OTM", "in_the_money": False, "intrinsic": 0.0}
    atm = fs.moneyness("CE", 1500, 1504, strike_step=10)
    assert atm["state"] == "ATM" and atm["in_the_money"] is True and atm["intrinsic"] == 4.0
    assert fs.moneyness("FUT", 1500, 1520) is None


@pytest.mark.parametrize("day, left, inside, exchange_pct", [
    (date(2026, 11, 16), 5, False, None),
    (date(2026, 11, 17), 4, True, 10),
    (date(2026, 11, 18), 3, True, 25),
    (date(2026, 11, 19), 2, True, 45),
    (date(2026, 11, 20), 1, True, 70),
])
def test_stock_option_delivery_window_by_sessions_left(day, left, inside, exchange_pct):
    out = fs.delivery_window(day=day, expiry=EXPIRY, underlying="RELIANCE", option_type="CE", side="LONG",
                             in_the_money=True, facts=facts())
    assert out["applies"] is True and out["sessions_left"] == left and out["inside"] is inside
    assert out["exchange_pct"] == exchange_pct


def test_broker_margin_for_a_long_itm_and_the_fresh_otm_block():
    e1 = fs.delivery_window(day=date(2026, 11, 20), expiry=EXPIRY, underlying="RELIANCE", option_type="CE",
                            side="LONG", in_the_money=True, facts=facts())
    assert e1["broker"] == {"sessions_left": 1, "pct": 25, "base": "CONTRACT_VALUE"}
    otm = fs.delivery_window(day=date(2026, 11, 20), expiry=EXPIRY, underlying="RELIANCE", option_type="CE",
                             side="LONG", in_the_money=False, facts=facts())
    assert otm["broker"] is None and otm["fresh_otm_long_blocked"] is True
    e2_otm = fs.delivery_window(day=date(2026, 11, 19), expiry=EXPIRY, underlying="RELIANCE", option_type="CE",
                                side="LONG", in_the_money=False, facts=facts())
    assert e2_otm["fresh_otm_long_blocked"] is False
    short_expiry = fs.delivery_window(day=EXPIRY, expiry=EXPIRY, underlying="RELIANCE", option_type="PE",
                                      side="SHORT", in_the_money=True, facts=facts())
    assert short_expiry["broker"]["take"] == "LOWER" and short_expiry["broker"]["or_nrml_multiple"] == 1.5


def test_an_index_option_never_gets_stock_option_treatment():
    for name in ("NIFTY", "NIFTY 50", "BANKNIFTY", "SENSEX"):
        out = fs.expiry_facts(day=date(2026, 11, 20), expiry=EXPIRY, underlying=name, option_type="CE",
                              strike=24000, spot=24100, lot_size=65, side="LONG", facts=facts())
        assert out["kind"] == "INDEX_OPTION" and out["settlement"] == "CASH"
        assert out["delivery"] is None and out["delivery_window"]["applies"] is False


def test_stock_option_delivery_value_direction_and_exercise_stt():
    out = fs.expiry_facts(day=date(2026, 11, 18), expiry=EXPIRY, underlying="RELIANCE", option_type="CE",
                          strike=1500, spot=1520, lot_size=500, side="LONG", facts=facts())
    assert out["kind"] == "STOCK_OPTION" and out["settlement"] == "PHYSICAL" and out["sessions_to_expiry"] == 3
    assert out["delivery"]["value_per_lot"] == 750000 and out["delivery"]["contract_value_per_lot"] == 760000
    assert out["delivery"]["direction"] == "TAKE"
    assert out["exercise_stt_per_lot"]["rupees"] == 15.0 and out["exercise_stt_per_lot"]["pct_of_intrinsic"] == 0.15
    short_call = fs.expiry_facts(day=date(2026, 11, 18), expiry=EXPIRY, underlying="RELIANCE", option_type="CE",
                                 strike=1500, spot=1520, lot_size=500, side="SHORT", facts=facts())
    assert short_call["delivery"]["direction"] == "GIVE" and short_call["exercise_stt_per_lot"] is None


def test_exercise_stt_is_dated_by_the_fee_schedule():
    assert fs.exercise_stt(20, 500, date(2026, 3, 24))["pct_of_intrinsic"] == 0.125
    assert fs.exercise_stt(20, 500, date(2026, 4, 28))["rupees"] == 15.0
    assert fs.exercise_stt(0, 500, date(2026, 4, 28)) is None


def test_no_rule_before_its_effective_date():
    old = {**facts(), "physical_settlement": [{**facts()["physical_settlement"][0], "effective_from": "2026-12-01"}]}
    out = fs.delivery_window(day=date(2026, 11, 20), expiry=EXPIRY, underlying="RELIANCE", option_type="CE",
                             side="LONG", in_the_money=True, facts=old)
    assert out["applies"] is None and fs.settlement("RELIANCE", date(2026, 11, 20), old) == fs.UNKNOWN


def test_calendar_spread_on_expiry_day_is_dated_per_segment():
    near, far = date(2026, 4, 28), date(2026, 5, 26)
    # single stock: before 5 May 2026 the expiring leg still had the offset (no rule known yet)
    assert fs.calendar_spread_benefit(day=near, leg_expiries=[near, far], underlying="RELIANCE")["benefit"] is None
    stock_day = date(2026, 5, 26)
    assert fs.calendar_spread_benefit(day=stock_day, leg_expiries=[stock_day, date(2026, 6, 30)],
                                      underlying="RELIANCE")["benefit"] is False
    assert fs.calendar_spread_benefit(day=stock_day, leg_expiries=[date(2026, 6, 30), date(2026, 7, 28)],
                                      underlying="RELIANCE")["benefit"] is True
    assert fs.calendar_spread_benefit(day=near, leg_expiries=[near, far], underlying="NIFTY")["benefit"] is False


def test_t3544_calendar_spread_rule_starts_on_the_clearing_implementation_dates():
    """Old facts: stock rule from 5 May 2026 (computed), index rule from 5 Feb 2026 (start not read)."""
    stock_day, later = date(2026, 5, 4), date(2026, 5, 26)
    assert fs.calendar_spread_benefit(day=stock_day, leg_expiries=[stock_day, later], underlying="RELIANCE")["benefit"] is False
    before = date(2026, 5, 1)
    assert fs.calendar_spread_benefit(day=before, leg_expiries=[before, later], underlying="RELIANCE")["benefit"] is None
    index_day, index_far = date(2025, 2, 27), date(2025, 3, 27)
    assert fs.calendar_spread_benefit(day=index_day, leg_expiries=[index_day, index_far], underlying="NIFTY")["benefit"] is False
    jan = date(2025, 1, 30)
    assert fs.calendar_spread_benefit(day=jan, leg_expiries=[jan, index_far], underlying="NIFTY")["benefit"] is None


def test_t3550_index_final_settlement_basis_is_dated():
    assert fs.index_final_settlement(date(2019, 12, 31)) == fs.UNKNOWN
    assert fs.index_final_settlement(date(2020, 1, 1)) == fs.INDEX_CLOSE
    assert fs.index_final_settlement(date(2026, 12, 6)) == fs.INDEX_CLOSE
    assert fs.index_final_settlement(date(2026, 12, 7)) == "INDEX_FROM_CONSTITUENT_VWAP_LAST_30_MIN_CTS"
    assert fs.index_final_settlement(date(2026, 11, 26), "BSE") == fs.INDEX_CLOSE   # T-3467: SEBI master circular
    assert fs.index_final_settlement(date(2024, 12, 29), "BSE") == fs.UNKNOWN       # before it no BSE source read
