"""T-4333 (owner 21 Nov 2026: "for the small-edge ones see how to tune them"): the late-day line tuned on development data only, walk-forward.

Pins: the variants and controls are exactly the pre-registration's (20 + 4 = 24 tries); each filter keeps what it names; each exit reads the session it names;
the pick is the best on the SELECTION window and needs 100 trades; the pick is kept only when it beats the live rule AND its own control on the later window with
a clustered t of 2 or more, otherwise the live rule stays; the live rule being the best is "nothing to change".
"""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta

from backtest.tools import late_day_tuning as ld
from shared.contracts.bar import Bar
from shared.session import IST

PRE = json.loads((ld.Path(__file__).resolve().parent.parent / "studies" / "t4333_late_day_tuning_preregistration.json").read_text(encoding="utf-8"))


def test_the_variants_and_controls_are_the_pre_registrations():
    assert list(PRE["variants"]["filters"]) == list(ld.FILTERS) and list(PRE["variants"]["exits"]) == list(ld.EXITS)
    assert len(ld.variants()) == PRE["variants"]["count"] == 20 and len(ld.controls()) == PRE["variants"]["controls"]["count"] == 4
    assert ld.variants()[0] == "ALL|NEXT_OPEN" and PRE["costs"].startswith("0.0202") and ld.COST_PCT == 0.0202
    assert PRE["tries"].startswith("24 ") and ld.SELECT_TO == "2021-12-31" and ld.LATER_FROM == "2022-01-01"


def _bars(day, opens):
    opened = datetime(day.year, day.month, day.day, 9, 15, tzinfo=IST)
    return [Bar(opened + timedelta(minutes=5 * i), o, o + 1, o - 1, o + 0.5, 0.0) for i, o in enumerate(opens)]


def test_each_exit_reads_the_session_it_names_and_a_missing_session_is_no_price():
    d1, d2 = date(2024, 3, 4), date(2024, 3, 5)
    by = {d1: _bars(d1, [100.0] * 5), d2: _bars(d2, [110.0 + k for k in range(20)])}
    days = [d1, d2]
    assert ld.exit_price(by, days, d1, "SAME_CLOSE") == 100.5
    assert ld.exit_price(by, days, d1, "NEXT_OPEN") == 110.0
    assert ld.exit_price(by, days, d1, "NEXT_CLOSE") == 129.5
    assert ld.exit_price(by, days, d1, "NEXT_M75") == 125.0, "the first bar at or after 75 minutes: the 16th bar's open"
    assert ld.exit_price(by, days, d2, "NEXT_OPEN") is None and ld.exit_price(by, days, d2, "NEXT_CLOSE") is None
    assert abs(ld.gross(100.0, 101.0) - 1.0) < 1e-9 and ld.gross(100.0, None) is None and ld.gross(0.0, 1.0) is None


def test_each_filter_keeps_what_it_names():
    mon, thu = date(2024, 3, 4), date(2024, 3, 7)
    assert ld.passes("ALL", thu, None, None, None)
    assert ld.passes("TREND_UP", mon, "TREND_UP", None, None) and not ld.passes("TREND_UP", mon, "RANGE", None, None)
    assert ld.passes("NOT_DOWN", mon, "RANGE", None, None) and not ld.passes("NOT_DOWN", mon, "TREND_DOWN", None, None) and not ld.passes("NOT_DOWN", mon, None, None, None)
    assert ld.passes("CALM", mon, None, 14.0, 15.0) and not ld.passes("CALM", mon, None, 16.0, 15.0) and not ld.passes("CALM", mon, None, None, None)
    assert ld.passes("MON_WED", mon, None, None, None) and not ld.passes("MON_WED", thu, None, None, None)


def _cell(mean, n, t=3.0):
    return {"n": n, "days": n, "mean": mean, "t": t}


def _table(chosen_select=0.3, live_select=0.1, n=200, later=(0.2, 3.0), vs_live=(0.1, 2.5), vs_control=(0.1, 2.2)):
    base = {"select": _cell(live_select, n), "later": _cell(0.15, n), "later_vs_live": {"diff": 0.0, "t": 0.0}, "later_vs_control": {"diff": 0.05, "t": 1.0}}
    t = {k: dict(base) for k in ld.variants()}
    t["TREND_UP|NEXT_CLOSE"] = {"select": _cell(chosen_select, n), "later": {"n": n, "days": n, "mean": later[0], "t": later[1]},
                                "later_vs_live": {"diff": vs_live[0], "t": vs_live[1]}, "later_vs_control": {"diff": vs_control[0], "t": vs_control[1]}}
    return t


def test_the_pick_is_the_best_on_the_selection_window_and_needs_enough_trades():
    assert ld.pick(_table()) == "TREND_UP|NEXT_CLOSE"
    assert ld.pick(_table(n=50)) is None, "fewer than 100 trades on the selection window: no pick"
    assert ld.pick(_table(chosen_select=0.05)) in ld.variants()


def test_a_pick_is_kept_only_when_it_beats_the_live_rule_and_its_own_control_on_the_later_window():
    t = _table()
    assert ld.verdict(t, "TREND_UP|NEXT_CLOSE")["kept"] is True
    assert ld.verdict(_table(vs_live=(0.1, 1.2)), "TREND_UP|NEXT_CLOSE")["kept"] is False
    assert ld.verdict(_table(vs_control=(0.1, 1.9)), "TREND_UP|NEXT_CLOSE")["kept"] is False
    assert ld.verdict(_table(vs_control=(-0.1, 2.5)), "TREND_UP|NEXT_CLOSE")["kept"] is False
    assert ld.verdict(_table(later=(0.2, 1.5)), "TREND_UP|NEXT_CLOSE")["kept"] is False
    v = ld.verdict(t, "ALL|NEXT_OPEN")
    assert v["kept"] is False and "nothing to change" in v["why"]
    assert ld.verdict(t, None)["kept"] is False


def test_the_clustered_t_and_the_difference_read_days_not_trades():
    days = ["a", "a", "b", "b", "c", "c"]
    got = ld.cluster_t([1.0, 3.0, 2.0, 2.0, 1.0, 3.0], days)
    assert got["n"] == 6 and got["days"] == 3 and got["mean"] == 2.0
    same = ld.difference([("a", 1.0), ("b", 2.0), ("c", 3.0)], [("a", 1.0), ("b", 2.0), ("c", 3.0)])
    assert same["diff"] == 0.0
    up = ld.difference([("a", 2.0), ("b", 3.0), ("c", 4.0)], [("a", 0.0), ("b", 1.0), ("c", 2.0)])
    assert up["diff"] == 2.0 and (up["t"] is None or up["t"] > 0)
