"""T-3767 wired: the Next up scan builds the relative-strength maps each close (each name against its sector, each sector against NIFTY, and
the dispersion line) and the opportunity board says them in words. Fixed session, SIMULATED candles. The old code had the pure maths only:
nothing read the scan's readings through it."""
from __future__ import annotations

import pytest

from ideas import opportunities_router as orr
from ideas.ideas import next_up
from ideas.tests.test_next_up_scanner import _Collector, _Service, _scan


@pytest.fixture()
def scanner():
    collector = _Collector()
    s = next_up.NextUpScanner(_Service(), read=collector)
    _scan(s, collector, 30)
    return s


def test_each_name_is_measured_against_the_mean_of_its_sector_and_the_sector_against_nifty(scanner):
    # AAA climbs, BBB falls, CCC is flat: all three are "Metals" (the three names the sector measure needs)
    session = scanner.rs["session"]
    stocks = session["stocks"]
    assert set(stocks) == {"AAA", "BBB", "CCC"} and session["sectors"]["Metals"]["n"] == 3
    assert stocks["AAA"]["rs_vs_sector"] > 0 > stocks["BBB"]["rs_vs_sector"]
    assert sum(v["rs_vs_sector"] for v in stocks.values()) == pytest.approx(0.0, abs=1e-3)   # a difference from the sector's own mean (4-digit rounding)
    assert stocks["AAA"]["ret"] - stocks["AAA"]["rs_vs_sector"] == pytest.approx(session["sectors"]["Metals"]["ret"], abs=1e-3)
    assert scanner.rs["15m"]["stocks"]["AAA"]["rs_vs_index"] is not None


def test_the_read_carries_the_day_shape_in_words_and_each_shortlisted_name_its_strength_against_its_sector(scanner):
    view = scanner.view()
    assert set(view["day_shape"]) == {"session", "fifteen_minutes"} and view["day_shape"]["session"]["state"] in ("rotation", "all together")
    aaa = next(p for p in view["shortlist"] if p["symbol"] == "AAA")
    assert aaa["rs_vs_sector"] > 0
    board = orr.build_board(view, {})
    assert board["day_shape"][0].startswith("Since yesterday's close: ") and board["day_shape"][1].startswith("Last 15 minutes: ")
    row = next(r for r in [*board["ranked"], *board["unproven"]] if r["name"] == "AAA")
    assert row["strength"].startswith("+") and "points against its sector since yesterday's close" in row["strength"]


def test_a_sector_with_too_few_scanned_names_gives_no_measure_not_zero():
    assert orr.strength_words({"rs_vs_sector": None, "rs15_vs_sector": None}) is None
    assert orr.strength_words({"rs_vs_sector": -0.5}) == "-0.50 points against its sector since yesterday's close"
