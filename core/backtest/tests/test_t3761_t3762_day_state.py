"""T-3761 / T-3762: day types, the call by the first hour and state base rates (backtest.research.day_state; session_record and bucket: shared.contracts.day_features). Hand-counted
fixtures on mocked 1-minute bars, no store, no clock. The old code had no day-type label, no call and no base-rate table."""
from __future__ import annotations

from datetime import date, datetime, timedelta

import pytest

from backtest.research import day_state as ds
from shared.contracts import day_features as df
from shared.contracts.bar import Bar
from shared.session import IST


def weekdays(n: int, start: date = date(2026, 8, 3)) -> list[date]:
    out, d = [], start
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d)
        d += timedelta(days=1)
    return out


def day_bars(day: date, points: list[tuple[int, float]]) -> list[Bar]:
    """1-minute bars from 09:15, the price moving in straight lines through (minute, price) points."""
    start = datetime(day.year, day.month, day.day, 9, 15, tzinfo=IST)
    out, prev = [], points[0][1]
    for (m0, p0), (m1, p1) in zip(points, points[1:]):
        for m in range(m0, m1):
            nxt = p0 + (p1 - p0) * (m + 1 - m0) / (m1 - m0)
            out.append(Bar(start + timedelta(minutes=m), prev, max(prev, nxt), min(prev, nxt), nxt, 0))
            prev = nxt
    return out


QUIET = [(0, 100.0), (60, 100.5), (200, 99.5), (374, 100.1)]       # a normal day: range 1.0 % of its low
UP = [(0, 100.0), (60, 101.5), (374, 102.4)]                         # up all day, close at the top
DOWN = [(0, 100.0), (60, 98.5), (374, 97.6)]
REV = [(0, 100.0), (60, 99.6), (374, 100.4)]                         # first hour down, closes above the open, range 0.9 %
FLATDAY = [(0, 100.0), (60, 100.2), (200, 99.7), (374, 100.05)]


def rec(day, points, prev_close=100.0):
    return df.session_record(day_bars(day, points), day, prev_close)


def quiet_history(n=20):
    return [rec(d, QUIET) for d in weekdays(n)]


def test_the_four_day_types_by_the_pre_registered_definitions():
    days = weekdays(21)
    earlier = quiet_history(20)
    assert ds.label_day(rec(days[20], UP), earlier) == ds.TREND_UP
    assert ds.label_day(rec(days[20], DOWN), earlier) == ds.TREND_DOWN
    assert ds.label_day(rec(days[20], REV), earlier) == ds.REVERSAL
    assert ds.label_day(rec(days[20], FLATDAY), earlier) == ds.RANGE


def test_a_big_range_whose_close_is_not_in_the_top_fifth_is_not_a_trend_day():
    days = weekdays(21)
    mid = [(0, 100.0), (60, 101.0), (200, 102.5), (374, 101.9)]    # range 2.5 %, close at 76 % of it: below the 80 % line
    r = rec(days[20], mid)
    assert ds.label_day(r, quiet_history(20)) == ds.RANGE
    assert r["range_pct"] > ds.TREND_RANGE_MULT * 1.0


def test_a_trend_close_needs_the_range_above_one_point_two_times_the_typical():
    days = weekdays(21)
    small = [(0, 100.0), (60, 100.6), (374, 101.1)]                # closes at the top but the range is 1.1 % (< 1.2 x 1.0 %)
    assert ds.label_day(rec(days[20], small), quiet_history(20)) == ds.RANGE


def test_fewer_than_twenty_earlier_sessions_is_not_labelled():
    days = weekdays(20)
    assert ds.label_day(rec(days[19], UP), quiet_history(19)) is None


def test_the_call_features_use_only_bars_before_the_call_minute():
    day = weekdays(1)[0]
    a, b = day_bars(day, UP), day_bars(day, [(0, 100.0), (60, 101.5), (374, 90.0)])   # the day diverges after the first hour
    ra, rb = df.session_record(a, day, 99.0), df.session_record(b, day, 99.0)
    assert ra["features"] == rb["features"] and ra["call_price"] == rb["call_price"]
    assert ra["features"]["gap_pct"] == pytest.approx(100.0 / 99.0 * 100 - 100)
    assert ra["features"]["drive_pct"] == pytest.approx(1.5)
    assert ra["call_price"] == pytest.approx(101.5)                 # the close of the 10:14 bar, the last before 10:15
    assert df.session_record([], day) is None


def test_history_labels_each_day_from_the_days_before_it_only():
    days = weekdays(25)
    recs = [rec(d, QUIET) for d in days[:21]] + [rec(days[21], UP)] + [rec(d, QUIET) for d in days[22:]]
    got = ds.history(recs)
    assert got[19]["day_type"] is None and got[20]["day_type"] == ds.RANGE and got[21]["day_type"] == ds.TREND_UP
    changed = ds.history(recs[:22] + [rec(d, DOWN) for d in days[22:]])       # later days change, earlier labels do not
    assert [r["day_type"] for r in changed[:22]] == [r["day_type"] for r in got[:22]]


def hist_rows(bucket, labels):
    return [{"day_type": t, "bucket": bucket} for t in labels]


B = ("gap_up", "drive_up", "wide_open_range")


def test_the_call_needs_enough_earlier_days_and_a_type_clearly_above_its_base_rate():
    base = hist_rows(("flat_open", "drive_weak", "narrow_open_range"), [ds.RANGE] * 200)
    few = hist_rows(B, [ds.TREND_UP] * 20)
    assert ds.call_day_type(B, base + few)["call"] is None and "only 20" in ds.call_day_type(B, base + few)["reason"]
    strong = hist_rows(B, [ds.TREND_UP] * 24 + [ds.RANGE] * 6)       # 80 % of 30; trend days are 24 of 230 on all days
    got = ds.call_day_type(B, base + strong)
    assert got["call"] == ds.TREND_UP and got["n"] == 30 and got["share"] == 0.8
    assert got["base_rate"] == round(24 / 230, 4) and got["interval"][0] > got["base_rate"]
    common = hist_rows(B, [ds.RANGE] * 20 + [ds.TREND_UP] * 10)      # the top type is the ordinary one: not above its base rate
    assert ds.call_day_type(B, hist_rows(("x", "y", "z"), [ds.RANGE] * 3000) + common)["call"] is None
    assert ds.call_day_type(None, base)["call"] is None
    assert ds.LABEL.startswith("RESEARCH / UNCALIBRATED")


def test_the_call_record_is_the_hit_rate_next_to_how_often_the_type_happens():
    rows = ([{"call": ds.TREND_UP, "day_type": ds.TREND_UP}] * 6 + [{"call": ds.TREND_UP, "day_type": ds.RANGE}] * 4
            + [{"call": None, "day_type": ds.RANGE}] * 30 + [{"call": None, "day_type": ds.TREND_UP}] * 6
            + [{"call": ds.REVERSAL, "day_type": ds.REVERSAL}] * 2)
    got = ds.grade_calls(rows)
    assert got["days"] == 48 and got["no_call"] == 36
    up = got["by_call"][ds.TREND_UP]
    assert (up["calls"], up["right"], up["hit_rate"]) == (10, 6, 0.6) and up["base_rate"] == round(12 / 48, 4)
    assert got["by_call"][ds.REVERSAL]["hit_rate"] == 1.0


def test_base_rates_are_hand_counted_with_the_all_days_rate_and_too_rare_states():
    def row(state, gap):
        return {"state": state, "outcomes": {"next_gap": gap, "close_vs_open": "up"}}
    rows = ([row("A", "up")] * 90 + [row("A", "down")] * 60 + [row("B", "up")] * 10 + [row("C", "down")] * 200)
    got = ds.base_rates(rows, lambda r: r["state"], columns=("next_gap", "close_vs_open"))
    assert got["days"] == 360
    a = got["states"]["A"]
    assert a["n"] == 150 and a["too_rare"] is False
    assert a["next_gap"]["up"]["k"] == 90 and a["next_gap"]["up"]["pct"] == 60.0
    assert a["next_gap"]["up"]["all_days_pct"] == round(100 / 360 * 100, 1)       # 100 "up" over all 360 days
    lo, hi = a["next_gap"]["up"]["interval"]
    assert lo < 0.6 < hi
    assert got["states"]["B"]["too_rare"] is True and got["states"]["B"]["words"] == "too rare to read"
    assert "next_gap" not in got["states"]["B"]
    assert ds.base_rates(rows, lambda r: None)["states"] == {}


def test_outcomes_of_reads_close_range_and_the_next_gap():
    day, nxt = weekdays(2)
    r = rec(day, UP)
    n = rec(nxt, QUIET, prev_close=r["close"])
    o = ds.outcomes_of(r, n, 1.0)
    assert o == {"close_vs_call": "up", "close_vs_open": "up", "range_vs_typical": "wider",
                 "next_gap": "down"}                       # the next open (100) is below this close (102.4)
    assert ds.outcomes_of(r, None, None)["next_gap"] is None and ds.outcomes_of(r, None, None)["range_vs_typical"] is None
