"""T-3225 Groww opening-range replication on a hand-made 1-minute session (no cache, no network). Pins: the first
close beyond the range enters at that close; a close beyond the other side stops it at that close (or at the level
under the level reading); no stop means out at the 15:29 bar (its close, or its open under that reading); a retest is
the next same-side close after a close back inside; a reversal is an other-side close after a close back inside (or
straight from outside under that reading); one trade a day per strategy; a break on the exit bar is no trade; Muhurat
and short sessions are left out; costs come from the dated futures block."""
from datetime import date, datetime, timedelta

import pytest

from backtest.tools import groww_orb_replication as g
from shared.session import IST
from shared.contracts.bar import Bar

DAY = date(2025, 3, 4)
OPEN = datetime(2025, 3, 4, 9, 15, tzinfo=IST)
EXIT = OPEN + timedelta(minutes=14)       # a 15-bar toy session: its last bar plays the 15:29 bar


def session(closes: list[float], first_high: float = 105.0, first_low: float = 95.0) -> list[Bar]:
    """Bar 0 sets the range high, bar 1 the low (5-minute range = bars 0-4); later bars open at the previous close."""
    bars, prev = [], 100.0
    for k, c in enumerate(closes):
        hi, lo = max(prev, c) + 0.5, min(prev, c) - 0.5
        if k == 0:
            hi = first_high
        if k == 1:
            lo = first_low
        bars.append(Bar(OPEN + timedelta(minutes=k), prev, hi, lo, c, 0.0))
        prev = c
    return bars


RANGE = [100, 100, 100, 100, 100]
# 09:20 106 breaks up; 09:21 103 back inside; 09:22 107 retest; 09:23 94 below the low: both longs stop, reversal short
STORY = RANGE + [106, 103, 107, 94, 93, 92, 92, 91, 91, 90]


def trades(closes, reading=g.Reading(), minutes=5, **kw):
    return g.day_trades(session(closes, **kw), minutes, 1, OPEN, EXIT, reading)


def test_breakout_enters_at_the_close_and_stops_at_the_close_beyond_the_other_side():
    t = trades(STORY)["BREAKOUT"]
    assert (t.side, t.entry, t.exit, t.outcome, t.points) == ("LONG", 106, 94, "STOP", -12)
    assert (t.range_high, t.range_low) == (105, 95)
    assert t.entry_at == (OPEN + timedelta(minutes=5)).isoformat() and t.first_break_at == t.entry_at


def test_level_reading_fills_the_stop_at_the_range_side():
    assert trades(STORY, g.Reading(stop_fill="level"))["BREAKOUT"].points == -11      # 95 - 106


def test_retest_is_the_next_same_side_close_after_a_close_back_inside():
    t = trades(STORY)["RETEST"]
    assert (t.side, t.entry, t.exit, t.outcome, t.points) == ("LONG", 107, 94, "STOP", -13)


def test_reversal_goes_the_other_way_and_runs_to_the_last_bar():
    t = trades(STORY)["REVERSAL"]
    assert (t.side, t.entry, t.exit, t.outcome, t.points) == ("SHORT", 94, 90, "TIME", 4)
    assert t.exit_at == EXIT.isoformat()


def test_no_stop_means_out_at_the_last_bar_close_or_its_open():
    closes = RANGE + [106, 107, 108, 108, 109, 109, 109, 110, 110, 111]
    t = trades(closes)
    assert (t["BREAKOUT"].exit, t["BREAKOUT"].points, t["BREAKOUT"].outcome) == (111, 5, "TIME")
    assert t["RETEST"] is None and t["REVERSAL"] is None                          # never back inside
    assert trades(closes, g.Reading(exit_at="open"))["BREAKOUT"].exit == 110      # the last bar's open


def test_a_break_on_the_exit_bar_is_no_trade_unless_that_reading():
    closes = RANGE + [100] * 9 + [106]
    assert trades(closes)["BREAKOUT"] is None
    t = trades(closes, g.Reading(entry_on_exit_bar=True))["BREAKOUT"]
    assert (t.entry, t.exit, t.points) == (106, 106, 0)


def test_reversal_needs_a_close_back_inside_unless_that_reading():
    closes = RANGE + [106, 94, 93, 93, 93, 93, 93, 93, 93, 92]
    assert trades(closes)["REVERSAL"] is None
    t = trades(closes, g.Reading(reversal_needs_inside=False))["REVERSAL"]
    assert (t.side, t.entry, t.points) == ("SHORT", 94, 2)


def test_retest_waits_through_an_opposite_break_unless_that_reading():
    closes = RANGE + [106, 100, 94, 100, 106, 106, 106, 106, 106, 108]
    t = trades(closes)
    assert (t["RETEST"].entry_at, t["RETEST"].points) == ((OPEN + timedelta(minutes=9)).isoformat(), 2)
    assert t["REVERSAL"].entry == 94
    assert trades(closes, g.Reading(retest_cancelled_by_opposite=True))["RETEST"] is None


def test_touch_reading_stops_on_the_low():
    closes = RANGE + [106, 96, 96, 96, 96, 96, 96, 96, 96, 96]    # bar lows 95.5: no touch of 95
    assert trades(closes, g.Reading(stop_trigger="touch", stop_fill="level"))["BREAKOUT"].outcome == "TIME"
    closes = RANGE + [106, 95.2, 96, 96, 96, 96, 96, 96, 96, 96]  # low 94.7 touches 95
    t = trades(closes, g.Reading(stop_trigger="touch", stop_fill="level"))["BREAKOUT"]
    assert (t.outcome, t.exit) == ("STOP", 95)


def test_range_without_the_first_bar():
    t = trades(RANGE + [104] + [104] * 9, g.Reading(range_skips_first_bar=True))["BREAKOUT"]
    assert t.range_high == 100.5 and t.entry == 104                       # bar 0's 105 is left out


def test_one_trade_a_day_per_strategy_and_range():
    later_breaks = STORY[:9] + [106, 94, 106, 94, 106, 90]
    out = g.day_trades(session(later_breaks), 5, 1, OPEN, EXIT, g.Reading())
    assert sum(1 for t in out.values() if t and t.kind == "BREAKOUT") == 1
    assert out["BREAKOUT"].entry == 106 and out["BREAKOUT"].exit == 94    # the first one only


def test_stats_and_filters():
    mk = lambda pts, at="10:00", pct=0.6, kind="BREAKOUT", m=60, first="09:40": g.Trade(
        "2025-03-04", kind, m, "LONG", f"2025-03-04T{at}:00+05:30", 100, "x", 100, "TIME", pts, 0, 0, pct,
        f"2025-03-04T{first}:00+05:30")
    s = g.stats([mk(10), mk(-5), mk(-5)])
    assert s == {"trades": 3, "points": 0.0, "win": round(1 / 3, 4), "pf": 1.0, "mean": 0.0}
    rows = g.table([mk(10), mk(4, at="12:30"), mk(3, pct=0.4), mk(7, kind="REVERSAL", m=60)])
    assert rows["F1 BREAKOUT|60 range>0.5% entry<12:00"]["trades"] == 1
    assert rows["SHARE|60"]["share"] == pytest.approx(1 / 3, abs=1e-4)
    retest = [mk(5, kind="RETEST", m=30, pct=0.4, at="10:40"), mk(5, kind="RETEST", m=30, pct=0.4, at="10:41")]
    assert g.table(retest)["F2 RETEST|30 range<=0.5% within 60m"]["trades"] == 1   # 61 minutes after is out


def test_compare_marks_agreement_within_tolerance():
    rows = g.compare({"BREAKOUT|60": {"trades": 1590, "points": 8000.0, "win": 0.515, "pf": 1.18}},
                     {"BREAKOUT|60": g.PUBLISHED["BREAKOUT|60"]})
    assert rows["BREAKOUT|60"]["verdict"] == "AGREE" and g.agreement(rows) == 4
    rows = g.compare({"BREAKOUT|5": {"trades": 1664, "points": 900.0}}, {"BREAKOUT|5": g.PUBLISHED["BREAKOUT|5"]})
    assert rows["BREAKOUT|5"]["verdict"] == "DIFFER"


def test_rates_scale_trades_and_leave_points_out():
    rows = g.compare_rates({"BREAKOUT|60": {"trades": 450, "points": -999.0, "win": 0.51, "pf": 1.16},
                            "SHARE|60": {"share": 0.21}}, 475)
    assert rows["BREAKOUT|60"]["ours"]["trades"] == round(450 / 475 * 1668)         # 1580 vs their 1579
    assert set(rows["BREAKOUT|60"]["checks"]) == {"trades", "win", "pf"} and rows["BREAKOUT|60"]["verdict"] == "AGREE"
    assert rows["SHARE|60"]["verdict"] == "AGREE"


def test_bar_adjusted_moves_the_proxy_by_the_measured_bar_effect():
    full = {"REVERSAL|5": {"trades": 100, "points": 1000.0}, "BREAKOUT|5": {"trades": 200, "points": 0.0}}
    exact = {"REVERSAL|5": {"trades": 30, "points": 200.0}, "BREAKOUT|5": {"trades": 50, "points": -100.0}}
    proxy = {"REVERSAL|5": {"trades": 20, "points": 100.0}, "BREAKOUT|5": {"trades": 50, "points": -50.0}}
    out = g.bar_adjusted(full, exact, proxy, 400, 100)
    assert out["REVERSAL|5"] == {"trades": 150, "points": 1400.0}                    # x1.5; +100 pts x 4
    assert out["BREAKOUT|5"] == {"trades": 200, "points": -200.0}
    assert out["SHARE|5"]["share"] == 0.75


def test_muhurat_and_short_sessions_are_left_out():
    import shared.session
    sched = shared.session.load()
    assert g.regular_session(date(2025, 3, 4), 375, 1, sched) == (True, "")
    assert g.regular_session(date(2024, 11, 1), 60, 1, sched)[0] is False          # Muhurat 2024
    assert g.regular_session(date(2021, 2, 24), 11, 5, sched)[0] is False          # 24 Feb 2021, 11 bars
    assert g.regular_session(date(2024, 1, 20), 75, 5, sched)[0] is True           # Saturday at regular times


def test_futures_cost_uses_the_dated_schedule():
    from backtest.core import load_config
    from option_charges import load_costs
    cost = g.futures_cost(load_config(), load_costs())
    t = lambda day: g.Trade(day, "BREAKOUT", 5, "LONG", "x", 20000.0, "x", 20000.0, "TIME", 0, 0, 0, 0, "x")
    old, new = cost(t("2022-06-01")), cost(t("2026-06-01"))
    assert 0 < old < new                       # STT on a futures sale 0.01 % (2022) -> 0.05 % (Apr 2026)
    assert new == pytest.approx(20000 * 0.05 / 100, rel=0.35)  # STT is most of it
