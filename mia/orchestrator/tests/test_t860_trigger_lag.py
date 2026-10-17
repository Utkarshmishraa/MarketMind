"""T-860: per staged idea, the trigger lag (underlying level cross -> IDEA -> ACTIVATED, minutes) and the minutes left
to the plan exit (resolved through market_schedule, never a literal); UNAVAILABLE with the reason when an event is
missing. SIMULATED fixtures only (no Kite, no orders)."""
from __future__ import annotations

from datetime import datetime, time

from orchestrator import session_outcomes as so
from orchestrator.ideas.series import IST
from orchestrator.tests.test_t236_session_outcomes import DAY, LEVELS, at, by_id, make, store
from replay_lab.outcomes import load_costs

REASONS = ["above previous-day high 100.00 since 09:55 IST", "above session VWAP 99.10"]
WATCH = ("WATCHLIST", "10:00", 5.0, dict(level=100.0, spot=101.0, reasons=REASONS))
IDEA = ("IDEA", "10:10", 5.1, dict(stop=4.2, targets=[6.0, 6.5, 7.2], reasons=REASONS + ["entry above ..."]))
IMMEDIATE = ("IDEA", "10:10", 5.1, dict(stop=4.2, targets=[6.0, 6.5, 7.2], condition="at",
                                         reasons=["above previous-day high 100.00", "entry at the 5-minute close"]))
ACT = ("ACTIVATED", "10:20", 5.1, dict(LEVELS))


def report(tmp_path, ideas, **kw):
    s = store(tmp_path)
    s.save_ideas(ideas)
    return so.build(s, DAY, load_costs(), **kw)


def test_t860_lag_and_minutes_left_on_a_staged_idea(tmp_path):
    rep = report(tmp_path, [make("S", [WATCH, IDEA, ACT], "ACTIVE")], plan_exit=time(15, 15))
    lag, left = by_id(rep)["S"]["trigger_lag"], by_id(rep)["S"]["minutes_to_plan_exit"]
    assert lag["status"] == "OK" and lag["reason"] is None and lag["level"] == 100.0
    assert lag["level_cross_at"] == at("09:55").isoformat()
    assert (lag["cross_to_idea_min"], lag["idea_to_activated_min"], lag["cross_to_activated_min"]) == (15.0, 10.0, 25.0)
    assert left == {**left, "status": "OK", "value": 295.0, "plan_exit_ist": "15:15"}


def test_t860_plan_exit_comes_from_the_schedule_not_a_literal(tmp_path):
    rep = report(tmp_path, [make("S", [WATCH, IDEA, ACT], "ACTIVE")])   # plan exit resolved per session
    resolved, _ = so.plan_exit_time(DAY)
    expected = (datetime.combine(DAY, resolved, IST) - at("10:20")).total_seconds() / 60
    left = by_id(rep)["S"]["minutes_to_plan_exit"]
    assert left["status"] == "OK" and left["value"] == expected and left["plan_exit_ist"] == resolved.strftime("%H:%M")
    assert left["source"] == so.PLAN_EXIT_SOURCE


def test_t860_missing_events_are_unavailable_with_the_reason(tmp_path):
    rep = report(tmp_path, [make("PEND", [WATCH, IDEA], "PENDING"), make("IMM", [IMMEDIATE, ACT], "ACTIVE"),
                            make("WATCH", [WATCH], "WATCH")], plan_exit=time(15, 15))
    rows = by_id(rep)
    assert rows["PEND"]["trigger_lag"]["status"] == "UNAVAILABLE" and rows["PEND"]["trigger_lag"]["reason"] == "not ACTIVATED"
    assert rows["PEND"]["trigger_lag"]["cross_to_idea_min"] == 15.0          # what is known is still shown
    assert rows["PEND"]["minutes_to_plan_exit"] == {**rows["PEND"]["minutes_to_plan_exit"], "status": "UNAVAILABLE",
                                                    "value": None, "reason": "not ACTIVATED"}
    assert rows["IMM"]["trigger_lag"]["status"] == "UNAVAILABLE"
    assert "immediate 5-minute breakout" in rows["IMM"]["trigger_lag"]["reason"]
    assert rows["IMM"]["trigger_lag"]["idea_to_activated_min"] == 10.0 and rows["IMM"]["minutes_to_plan_exit"]["value"] == 295.0
    assert "no IDEA event" in rows["WATCH"]["trigger_lag"]["reason"]


def test_t860_unresolved_plan_exit_and_other_families(tmp_path):
    rep = report(tmp_path, [make("S", [WATCH, IDEA, ACT], "ACTIVE"), make("E", [ACT], "ACTIVE", family="BREAKOUT")],
                 plan_exit=None)
    left = by_id(rep)["S"]["minutes_to_plan_exit"]
    assert left["status"] == "UNAVAILABLE" and left["value"] is None and left["reason"]
    assert by_id(rep)["E"]["trigger_lag"] is None and by_id(rep)["E"]["minutes_to_plan_exit"] is None
