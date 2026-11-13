"""T-3526: cash-equity tenure labels with the stored thesis and time stop (ideas/ideas/equity_tenure.py)."""
from __future__ import annotations

from datetime import date, datetime

from ideas.ideas import equity_tenure as et
from ideas.ideas.lifecycle import open_idea
from ideas.ideas.series import IST

PARAMS = {"equity": {"flash": {"max_sessions": 10}, "short_term": {"max_sessions": 63}}}


def idea(horizon, kind="EQUITY", reasons=("breakout over the 20-session high on 2.1x volume",)):
    return open_idea(idea_id=f"x-{horizon}-{kind}", kind=kind, symbol="RELIANCE", side="BUY", family="BREAKOUT",
                     horizon=horizon, entry=1500.0, entry_at=datetime(2026, 11, 16, 10, 0, tzinfo=IST), stop=1470.0,
                     targets=[1560.0], reasons=list(reasons), opened_session=date(2026, 11, 16))


def test_the_ranges_are_ordered_without_gaps_and_investment_is_unavailable():
    rows = et.load_tenures()
    assert [r["id"] for r in rows] == ["intraday", "swing", "positional", "investment"]
    for a, b in zip(rows, rows[1:]):
        assert b["min_sessions"] == a["max_sessions"] + 1
    invest = next(c for c in et.choices(rows) if c["id"] == "investment")
    assert invest["available"] is False and "fundamentals" in invest["reason"]


def test_todays_horizons_map_through_their_time_stop():
    rows = et.load_tenures()
    assert et.record(idea("FLASH"), PARAMS, rows)["id"] == "swing"
    assert et.record(idea("SHORT_TERM"), PARAMS, rows)["id"] == "positional"
    assert et.record(idea("INTRADAY"), PARAMS, rows)["id"] == "intraday"
    assert et.record(idea("OPTION", kind="OPTION"), PARAMS, rows) is None


def test_the_record_carries_the_thesis_and_a_session_dated_time_stop():
    rec = et.record(idea("FLASH"), PARAMS, et.load_tenures())
    assert rec["thesis"] == "breakout over the 20-session high on 2.1x volume"
    # 10 sessions counting Mon 16 Nov 2026 as 1; Tue 24 Nov 2026 is an NSE holiday
    assert rec["time_stop"] == {"sessions": 10, "exit_by_session": "2026-11-30", "at": "session close"}
    assert rec["status"] == "UNCALIBRATED" and rec["available"] is True


def test_stamp_writes_the_record_on_new_idea_events_only_of_stock_ideas():
    ideas = [idea("FLASH"), idea("OPTION", kind="OPTION")]
    assert et.stamp(ideas, PARAMS) == 1
    assert ideas[0].events[0].detail[et.STAMP_KEY]["label"] == "Swing"
    assert et.STAMP_KEY not in ideas[1].events[0].detail
