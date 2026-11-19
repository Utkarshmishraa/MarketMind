"""T-3767: the intraday relative-strength map (backtest.research.relative_strength). Hand-counted fixtures on mocked bars and
returns; no store. The old code had RS only as a signal-side research feature, no stock / sector / index map."""
from __future__ import annotations

from datetime import datetime, timedelta

import pytest

from backtest.research import relative_strength as rs
from shared.contracts.bar import Bar
from shared.session import IST

T0 = datetime(2026, 11, 20, 9, 15, tzinfo=IST)


def test_window_return_runs_from_the_first_open_to_the_last_close_inside_the_window():
    bars = [Bar(T0 + timedelta(minutes=k), 100 + k, 101 + k, 99 + k, 100.5 + k, 0) for k in range(30)]
    assert rs.window_return(bars, T0, T0 + timedelta(minutes=15)) == pytest.approx((114.5 - 100.0) / 100.0 * 100)   # bars 0..14
    assert rs.window_return(bars, T0 + timedelta(hours=2), T0 + timedelta(hours=3)) is None
    assert rs.window_return([Bar(T0, 0.0, 1, 0, 1, 0)], T0, T0 + timedelta(minutes=5)) is None


SECTOR = {"A1": "BANK", "A2": "BANK", "A3": "BANK", "B1": "IT", "B2": "IT", "B3": "IT", "C1": "AUTO", "C2": "AUTO"}


def test_stock_sector_and_index_rs_are_differences_of_window_returns():
    returns = {"A1": 1.0, "A2": 0.5, "A3": 0.0, "B1": -0.6, "B2": -0.3, "B3": 0.0, "C1": 2.0, "C2": 2.0, "X": None}
    m = rs.rs_map(returns, SECTOR, 0.2)
    assert m["sectors"]["BANK"] == {"ret": 0.5, "n": 3, "rs_vs_index": 0.3}
    assert m["sectors"]["IT"]["ret"] == -0.3 and m["sectors"]["IT"]["rs_vs_index"] == -0.5
    assert m["sectors"]["AUTO"]["ret"] is None and "too few names" in m["sectors"]["AUTO"]["words"]      # 2 names < 3
    assert m["stocks"]["A1"] == {"ret": 1.0, "sector": "BANK", "rs_vs_sector": 0.5, "rs_vs_index": 0.8}
    assert m["stocks"]["C1"]["rs_vs_sector"] is None and m["stocks"]["C1"]["rs_vs_index"] == 1.8
    assert "X" not in m["stocks"] and m["label"].startswith("RESEARCH / UNCALIBRATED")


def test_dispersion_says_rotation_when_a_third_of_the_sectors_go_against_the_index():
    up = {"S1": {"ret": 0.6}, "S2": {"ret": 0.5}, "S3": {"ret": 0.4}, "S4": {"ret": -0.5}, "S5": {"ret": 0.7}, "S6": {"ret": 0.3}}
    assert rs.dispersion(up, 0.4) == {"state": "all together", "against_index": 1, "sectors": 6,
                                       "words": "all together: 1 of 6 sectors moving against the index"}
    up["S3"] = {"ret": -0.4}
    got = rs.dispersion(up, 0.4)
    assert got["state"] == "rotation" and got["against_index"] == 2 and got["words"].startswith("rotation: 2 of 6")
    assert rs.dispersion(up, None)["state"] == "not read" and rs.dispersion({}, 0.4)["state"] == "not read"
    flat = {"S1": {"ret": 0.5}, "S2": {"ret": -0.5}, "S3": {"ret": 0.01}}
    assert rs.dispersion(flat, 0.0)["state"] == "rotation"           # a flat index with sectors pulling apart


def test_turns_need_a_sign_change_with_a_band_on_each_side():
    before = {"stocks": {"A": {"rs_vs_sector": -0.5}, "B": {"rs_vs_sector": 0.5}, "C": {"rs_vs_sector": 0.05}, "D": {"rs_vs_sector": None},
                         "E": {"rs_vs_sector": 0.5}}}
    after = {"stocks": {"A": {"rs_vs_sector": 0.4}, "B": {"rs_vs_sector": -0.2}, "C": {"rs_vs_sector": -0.5}, "D": {"rs_vs_sector": 0.5},
                        "E": {"rs_vs_sector": 0.05}, "F": {"rs_vs_sector": 1.0}}}
    got = rs.turns(before, after)
    assert [(t["symbol"], t["turn"]) for t in got] == [("A", "up"), ("B", "down")]    # C started inside the band, E ended in it


def test_the_leader_and_its_record():
    stocks = {"A": {"rs_vs_sector": 0.5, "sector": "BANK"}, "B": {"rs_vs_sector": 0.9, "sector": "IT"},
              "C": {"rs_vs_sector": 0.9, "sector": "IT"}, "D": {"rs_vs_sector": None, "sector": "IT"}}
    assert rs.leader(stocks) == "B" and rs.leader(stocks, "BANK") == "A" and rs.leader({}) is None
    got = rs.grade_leaders([{"rs_at_close": 0.3}, {"rs_at_close": -0.2}, {"rs_at_close": 0.0}, {"rs_at_close": None}, {"rs_at_close": 1.1}])
    assert (got["days"], got["read"], got["beat"], got["unread"]) == (5, 4, 2, 1)
    assert got["line"] == "the RS leader at the call beat its sector to the close 2 of 4 times"
    assert rs.grade_leaders([])["line"] == "no record yet"
