"""T-4180: an old index candle store can hold a level step where two fetches were joined (seen at 2016-01 and 2018-11).
The coverage report called every index NOT_APPLICABLE and never looked: it now lists an index's overnight steps over
INDEX_STEP_HEURISTIC (UNCALIBRATED) for review, apart from a stock's split-sized jumps. SIMULATED bars, no clock."""
from datetime import date

from backtest.tools import coverage_report as cr

MON, TUE, WED = date(2026, 10, 12), date(2026, 10, 13), date(2026, 10, 14)


def k(d):
    return f"{d.isoformat()}T00:00:00+05:30"


def test_an_index_overnight_step_is_listed_for_review_and_a_normal_gap_is_not():
    rows = [[k(MON), 100, 101, 99, 100, 0], [k(TUE), 112, 113, 111, 112, 0], [k(WED), 113, 114, 112, 113, 0]]
    s = cr.series_stats(rows, "day", True, cr.Calendar(), jumps=True, jump_limit=cr.INDEX_STEP_HEURISTIC)
    assert s["jumps"] == [{"session": TUE.isoformat(), "previous_close": 100.0, "open": 112.0, "ratio": 1.12}]
    calm = cr.series_stats([[k(MON), 100, 101, 99, 100, 0], [k(TUE), 105, 106, 104, 105, 0]], "day", True,
                           cr.Calendar(), jumps=True, jump_limit=cr.INDEX_STEP_HEURISTIC)
    assert calm["jumps"] == []
    # the stock limit (25 %) would not have seen a 12 % step: the index uses its own
    stock_rule = cr.series_stats(rows, "day", True, cr.Calendar(), jumps=True)
    assert stock_rule["jumps"] == []


def test_the_summary_counts_index_steps_and_the_row_keeps_the_adjustment_not_applicable():
    row = {"symbol": "NIFTY 50", "interval": "day", "dataset": cr.MERGED, "adjustment": cr.NOT_APPLICABLE,
           "sessions_held": 3, "index_steps": [{"session": "2018-11-01", "previous_close": 100.0, "open": 90.0, "ratio": 0.9}]}
    quiet = {"symbol": "NIFTY BANK", "interval": "day", "dataset": cr.MERGED, "adjustment": cr.NOT_APPLICABLE,
             "sessions_held": 3, "index_steps": []}
    assert cr.summarise([row, quiet])["day|merged"]["index_steps"] == 1
