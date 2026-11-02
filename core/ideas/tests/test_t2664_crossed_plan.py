"""T-2664 (2 Nov 2026): the NIFTY plan said "bullish above 23,118; bearish below 23,213" with the first downside target
23,138 above the bullish trigger. Root cause: the band is bullish above the previous-day high and bearish below the
opening-range low (staged.index_levels), so an open above the previous-day high crosses them. A crossed plan says it is
not clear: no bias line, no levels, targets or watch contracts on the inbox card, the Desk strip or the ladder.
"""
from __future__ import annotations

from datetime import date, datetime

from ideas.ideas.messages import render_index_levels
from ideas.ideas.series import IST, Bar
from ideas.ideas.staged import band_crossed, index_levels, staged_defaults
from ideas.tests.test_ideas_engine import ctx

DAY = date(2026, 11, 2)
AT = datetime(2026, 11, 2, 9, 30, tzinfo=IST)
PREV = ctx(session=date(2026, 10, 30), high=23118.1, low=22950.0, close=23080.0, atr=200.0)
GAP_UP = [Bar(datetime(2026, 11, 2, 9, 15, tzinfo=IST), 23250, 23290, 23212.65, 23270, 0)]   # opened above the PDH
INSIDE = [Bar(datetime(2026, 11, 2, 9, 15, tzinfo=IST), 23050, 23100, 23010.0, 23060, 0)]


def test_a_gap_open_above_the_previous_day_high_is_a_crossed_plan_that_says_not_clear():
    plan = index_levels("NIFTY", PREV, GAP_UP, staged_defaults())
    assert plan["bullish_above"] == 23118.1 and plan["bearish_below"] == 23212.65
    assert plan["band"] == "CROSSED" and "not clear" in plan["band_reason"]
    text = render_index_levels(plan, AT)
    assert "not clear today" in text and "23,118" in text and "23,213" in text
    assert "Bias: bullish above" not in text and "sustained" not in text     # old: the inverted band and its targets


def test_an_ordinary_open_keeps_the_band_and_its_targets_on_the_right_side():
    plan = index_levels("NIFTY", PREV, INSIDE, staged_defaults())
    assert "band" not in plan and plan["bullish_above"] >= plan["bearish_below"]
    assert min(plan["upside"]) > plan["bullish_above"] and max(plan["downside"]) < plan["bearish_below"]
    assert "Bias: bullish above 23,118; bearish below 23,010." in render_index_levels(plan, AT)


def test_a_stored_crossed_plan_shows_no_levels_on_the_desk_or_the_ladder():
    from ideas import premarket_plan as pp
    row = {"event_id": "INDEX_PLAN:NIFTY:2026-11-02", "event_at": AT.isoformat(), "status": "INFO_ONLY",
           "payload": {"bullish_above": 23118.1, "bearish_below": 23212.65, "upside": [23170, 23214, 23298],
                       "downside": [23138, 23091, 23004], "atr": 200.0, "previous_close": 23080.0,
                       "contracts": {"CE": {"label": "NIFTY X CE", "lot_size": 75}}, "session": "2026-11-02"}}
    entry = pp._plan_entry(row, AT)
    assert entry["band"] == "CROSSED" and entry["text"].startswith("Plan not clear today")
    assert entry["levels"]["bullish_above"] is None and entry["levels"]["downside"] == [] and entry["contracts"] == {}
    ladder = pp.nifty_ladder([], DAY, row, staged_defaults())
    assert ladder["above"] is None and ladder["below"] is None and "not clear" in ladder["reason"]
    fine = {**row, "payload": {**row["payload"], "bearish_below": 23010.0}}
    assert pp._plan_entry(fine, AT)["band"] == "CLEAR" and band_crossed(fine["payload"]) is None
