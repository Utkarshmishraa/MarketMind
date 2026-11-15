"""T-3611 step 8: the pre-market plan's calendar.events_upcoming (the Dashboard Events card's Coming up group): results and
board-meeting dates and scheduled releases (scheduled time, and the actual once seen) after today and the next shown
session, nearest first, capped; never today's or the next session's rows twice, never an expiry or holiday. Failed before
step 8: the calendar had no upcoming list, so a results date a week out was only the one "next listed" line. SIMULATED
events; fixed dates."""
from __future__ import annotations

from datetime import date

from ideas import premarket_plan as pp

TODAY, NEXT = date(2026, 11, 13), date(2026, 11, 16)
EVENTS = [
    {"date": TODAY, "kind": "RESULTS", "label": "SIMULATED today", "symbols": []},
    {"date": NEXT, "kind": "RESULTS", "label": "SIMULATED next session", "symbols": []},
    {"date": date(2026, 11, 20), "kind": "EXPIRY", "label": "SIMULATED expiry", "symbols": []},
    {"date": date(2026, 11, 19), "kind": "OTHER", "label": "SIMULATED US CPI: scheduled 19:00 IST, released 19:00 IST", "symbols": []},
    {"date": date(2026, 11, 18), "kind": "RESULTS", "label": "Results (F&O stocks): SIMULATED", "symbols": []},
    {"date": date(2026, 11, 25), "kind": "HOLIDAY", "label": "SIMULATED holiday", "symbols": []},
]


def test_the_coming_up_group_lists_results_and_releases_after_the_shown_days():
    rows = pp.calendar_block(TODAY, EVENTS, [], None, set(), None, NEXT)["events_upcoming"]
    assert [(r["date"], r["label"]) for r in rows] == [
        ("2026-11-18", "Results (F&O stocks): SIMULATED"),
        ("2026-11-19", "SIMULATED US CPI: scheduled 19:00 IST, released 19:00 IST")]
    assert rows[0]["source"] == "config/event_calendar.yaml"


def test_the_list_is_capped():
    many = [{"date": date(2026, 11, 17 + i % 10), "kind": "RESULTS", "label": f"r{i:02d}", "symbols": []} for i in range(30)]
    assert len(pp.upcoming_events(many, TODAY, NEXT)) == pp.UPCOMING_MAX
