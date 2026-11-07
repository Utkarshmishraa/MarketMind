"""The stock EMA 9/20 45-minute hold study (owner 7 Nov 2026): the contract each plan buys, the expiry week, the daily turn read on closed days only, one
position at a time per stock, and a luck test that moves whole days on one shared calendar. Mocked numbers; nothing reads a data file."""
from __future__ import annotations

from datetime import date, timedelta

import numpy as np

from backtest.tools import stock_ema45_hold_study as s

SEP_E, OCT_E = date(2023, 9, 28), date(2023, 10, 26)


def weekdays(first: date, last: date) -> list[date]:
    out, day = [], first
    while day <= last:
        if day.weekday() < 5:
            out.append(day)
        day += timedelta(days=1)
    return out


CAL = weekdays(date(2023, 9, 1), date(2023, 10, 31))
LEFT = lambda day, expiry: s.sessions_left(CAL, day, expiry)   # noqa: E731
BOOK = [SEP_E, OCT_E, date(2023, 11, 30)]


def at(day: date) -> int:
    return CAL.index(day)


def test_sessions_left_counts_as_the_live_rule_and_past_the_calendar():
    assert LEFT(date(2023, 9, 22), SEP_E) == 4     # Mon, Tue, Wed, Thu: E-4
    assert LEFT(SEP_E, SEP_E) == 0
    assert s.sessions_left(CAL, date(2023, 10, 30), date(2023, 11, 3)) == 4     # 31 Oct, then 1-3 Nov past its end


def test_roll_keeps_the_whole_hold_and_only_leaves_the_month_when_the_hold_would_enter_its_expiry_week():
    assert s.roll_plan(CAL, at(date(2023, 9, 20)), 2, BOOK, LEFT) == (SEP_E, at(date(2023, 9, 22)))     # exits on E-4: this month
    assert s.roll_plan(CAL, at(date(2023, 9, 21)), 2, BOOK, LEFT) == (OCT_E, at(date(2023, 9, 25)))     # would exit on E-3
    assert s.roll_plan(CAL, at(date(2023, 9, 20)), 3, BOOK, LEFT) == (OCT_E, at(date(2023, 9, 25)))
    assert s.roll_plan(CAL, len(CAL) - 2, 2, BOOK, LEFT) is None     # no session left to exit in


def test_cut_stays_in_the_month_and_the_expiry_week_ends_the_hold_early():
    assert s.cut_plan(CAL, at(date(2023, 9, 12)), 2, BOOK, LEFT) == (SEP_E, at(date(2023, 9, 14)))
    assert s.cut_plan(CAL, at(date(2023, 9, 21)), 2, BOOK, LEFT) == (SEP_E, at(date(2023, 9, 22)))     # E-5: one night, out at the E-4 close
    assert s.cut_plan(CAL, at(date(2023, 9, 25)), 2, BOOK, LEFT) == (SEP_E, at(date(2023, 9, 25)))     # inside E-4: out the same day


def test_the_same_day_plan_takes_the_nearest_monthly_with_the_routes_sessions_left():
    assert s.same_day_plan(CAL, at(date(2023, 9, 25)), BOOK, LEFT, 3) == (SEP_E, at(date(2023, 9, 25)))
    assert s.same_day_plan(CAL, at(date(2023, 9, 26)), BOOK, LEFT, 3) == (OCT_E, at(date(2023, 9, 26)))


def test_first_otm_is_above_the_spot_even_on_a_strike():
    assert s.first_otm(1012.0, 20.0) > 1012.0 and s.first_otm(1000.0, 20.0) == 1020.0


def falling_then_rising() -> tuple[list, list, list, list]:
    closes = [200.0 - i for i in range(40)] + [160.0 + 3 * i for i in range(1, 21)]
    highs, lows = [c + 1 for c in closes], [c - 1 for c in closes]
    volumes = [100.0] * 60
    volumes[50:] = [400.0] * 10
    return highs, lows, closes, volumes


def test_the_daily_turn_needs_both_and_counts_from_the_earlier_of_the_two():
    facts = s.daily_facts(*falling_then_rising())
    assert not facts["up"][39] and facts["up"][-1]
    first = int(np.argmax(facts["up"]))
    assert facts["since"][first + 2] == facts["since"][first] + 2 and facts["since"][first] < 15     # both turned within that many sessions
    assert facts["ratio"][first] > 0


def test_a_daily_rule_reads_the_last_closed_day_never_the_session_itself():
    daily_days = weekdays(date(2023, 9, 4), date(2023, 9, 8))
    facts = {"known": np.ones(5, dtype=bool), "up": np.array([False, False, False, False, True]), "since": np.array([9, 9, 9, 9, 0]), "ratio": np.full(5, 3.0)}
    masks = s.filter_masks(facts, daily_days, [date(2023, 9, 8), date(2023, 9, 11)])
    assert masks["daily up"].tolist() == [False, True]     # Friday turned up: Friday's own session does not know it yet
    assert masks["daily not up yet"].tolist() == [True, False]
    assert masks["daily turned within 3 sessions"].tolist() == [False, True]
    assert masks["daily turned within 5 sessions, 2x volume on the cross day"].tolist() == [False, True]
    assert s.filter_masks(facts, daily_days, [date(2023, 9, 4)])["daily not up yet"].tolist() == [False]     # no closed day: neither reading


def test_one_position_at_a_time_and_a_pick_with_no_price_holds_nothing():
    exits = np.array([[2], [1], [2], [5], [5], [5]])
    valid = np.array([[True], [True], [True], [False], [True], [True]])
    kept = s.one_at_a_time(np.arange(6), np.zeros(6, dtype=int), exits, valid)
    assert kept.tolist() == [0, 4]     # 1, 2 held; 3 could not be priced; 4 taken; 5 held


def test_the_luck_test_reads_another_days_outcome_at_the_same_slot_and_a_day_the_stock_lacks_counts_for_nothing():
    y = np.array([[1.0, 10.0], [2.0, 20.0], [3.0, 30.0]], dtype=np.float32)
    where = np.array([0, 2, 3])     # the stock has no session at calendar place 1
    maps = np.array([[0, 1, 2, 3], [1, 0, 2, 3], [2, 3, 1, 0]])
    days, slots = np.array([0, 2]), np.array([1, 0])
    sums, counts = s.luck_reads(y, where, days, slots, maps)
    assert sums.tolist() == [13.0, 3.0, 21.0] and counts.tolist() == [2, 1, 2]
