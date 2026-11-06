"""T-3030 (owner 6 Nov 2026): the Dashboard NIFTY plan drawer listed the 2, 3 and 5 Nov plans as "above Not available ·
below Not available". Root cause: those were gap-up days (NIFTY opened above the previous-day high, so the band is
CROSSED, T-2664); the read model blanks a crossed plan's levels and the history row carried no reason, so the drawer
fell back to "Not available". Every plan entry now carries ``levels_reason`` when it shows no level.
"""
from __future__ import annotations

from datetime import date, datetime

from ideas import premarket_plan as pp
from ideas.ideas.series import IST, Bar
from ideas.ideas.staged import index_levels, staged_defaults
from ideas.tests.test_ideas_engine import ctx

DAY = date(2026, 11, 5)
AT = datetime(2026, 11, 5, 9, 30, tzinfo=IST)
NOW = datetime(2026, 11, 6, 7, 30, tzinfo=IST)
PREV = ctx(session=date(2026, 11, 4), high=23961.0, low=23700.0, close=23960.6, atr=297.39)


def _row(payload: dict, day: date = DAY) -> dict:
    return {"event_id": f"INDEX_PLAN:NIFTY:{day.isoformat()}", "event_at": AT.isoformat(), "status": "LAPSED",
            "payload": {**payload, "session": day.isoformat()}}


def test_a_gap_up_day_like_5_nov_keeps_its_reason_in_the_history():
    # 15 one-minute opening bars 09:15-09:29, all above the previous-day high (5 Nov: opening-range low 24,306)
    opening = [Bar(datetime(2026, 11, 5, 9, 15 + i, tzinfo=IST), 24350, 24400, 24306.0 + i, 24380, 0) for i in range(15)]
    plan = index_levels("NIFTY", PREV, opening, staged_defaults())
    block = pp.session_plan_block({"as_of": NOW.isoformat()}, {"today": None, "history": [_row(plan)]}, NOW)
    entry = block["history"][0]
    assert entry["levels"]["bullish_above"] is None and entry["levels"]["bearish_below"] is None
    assert entry["levels_reason"] and "opened above the previous-day high 23,961" in entry["levels_reason"]   # old: no field


def test_an_ordinary_day_has_no_levels_reason_and_a_missing_level_says_so():
    ok = _row({"bullish_above": 23810.85, "bearish_below": 23700.8, "atr": 299.9, "previous_close": 23810.85})
    assert pp._plan_entry(ok, NOW)["levels_reason"] is None
    half = _row({"bullish_above": 23810.85, "bearish_below": None})
    assert pp._plan_entry(half, NOW)["levels_reason"] == "the stored plan has no bearish below level"
