"""User decisions 9 Oct 2026 (alert-flow audit follow-up):
(2) no count cap for STOCK ideas (notifications.equity_count_limits: false), min score 60 kept;
(3) approve lane shows 15 rows (alerts.yaml queue.visible_max);
(4) the approval window after ACTIVATED / NEW_IDEA counts from DETECTION (inbox received_at), not the bar time."""
from __future__ import annotations

import copy
from datetime import date, datetime, time, timedelta

from ideas import alert_budget as ab
from ideas.ideas import monitor
from ideas.ideas.lifecycle import open_idea
from shared.contracts.ideas_params import load_params
from ideas.ideas.policy import apply_notification_budget
from shared.session import IST

PARAMS = load_params()
DAY = date(2026, 10, 5)
CFG = monitor.load_monitoring()


def ist(hm: str, day: date = DAY) -> datetime:
    return datetime.combine(day, time.fromisoformat(hm), IST)


def stock(n: int, score: float = 80.0, side: str = "BUY"):
    return open_idea(idea_id=f"s{n}", kind="EQUITY", symbol=f"S{n}", side=side, family="BREAKOUT", horizon="FLASH",
                     entry=100, entry_at=ist(f"10:{n:02d}"), stop=95, targets=[105], reasons=["r"],
                     opened_session=DAY, score=score)


# ── (2) stock ideas: no count cap; T-3110 (owner 6 Nov 2026): no score cut either ──

def test_committed_config_has_no_stock_count_cap_and_keeps_the_old_cap():
    budget = PARAMS["notifications"]
    assert budget["equity_count_limits"] is False
    assert budget["equity_per_side_per_session"] == 5   # kept for rollback


def test_without_the_stock_cap_every_stock_idea_notifies_whatever_its_score():
    ideas = [stock(n) for n in range(12)] + [stock(20, score=59.0)]
    params = copy.deepcopy(PARAMS)
    params["notifications"]["max_live_per_day"] = None   # owner 9 Dec 2026: the shipped daily cap is its own test (test_edge_only_live_ideas)
    apply_notification_budget(ideas, params)
    assert all(i.notify for i in ideas)


def test_rollback_switch_restores_the_per_side_cap():
    params = copy.deepcopy(PARAMS)
    params["notifications"]["equity_count_limits"] = True
    ideas = [stock(n) for n in range(7)]
    apply_notification_budget(ideas, params)
    assert [i.notify for i in ideas] == [True] * 5 + [False] * 2
    assert ideas[5].silent_reasons["*"] == {"reason": "session_budget", "cap": 5}
    # T-3092 (owner 6 Nov 2026): a missing key means off
    del params["notifications"]["equity_count_limits"]
    ideas = [stock(n) for n in range(7)]
    apply_notification_budget(ideas, params)
    assert sum(i.notify for i in ideas) == 7


# ── (3) approve lane shows 15 rows ──

def test_approve_lane_shows_fifteen_rows():
    assert ab.load_config()["queue_visible_max"] == 15


# ── (4) approval window counts from detection ──

def activated(bar: str, received: str | None, event_type: str = "ACTIVATED", day: date = DAY) -> dict:
    row = {"event_id": f"i1:{event_type}", "category": "OPTION_IDEA", "status": "PENDING_APPROVAL",
           "event_at": ist(bar).isoformat(), "payload": {"idea_id": "i1", "event_type": event_type}}
    if received:
        row["received_at"] = ist(received, day).isoformat()
    return row


def active(bar: str, detected: str | None = None) -> dict:
    event = {"type": "ACTIVATED", "at": ist(bar).isoformat()}
    if detected:
        event["detected_at"] = ist(detected).isoformat()
    return {"idea_id": "i1", "status": "ACTIVE", "events": [event]}


def test_late_detected_activation_stays_approvable_for_30_minutes_after_detection():
    row = activated("12:31", "12:50")   # bar 12:31, detected 19 minutes late
    idea = active("12:31", "12:50")
    assert monitor.lapse_reason(row, idea, ist("13:01"), CFG) is None     # the old bar-time rule lapsed it here
    assert monitor.lapse_reason(row, idea, ist("13:19"), CFG) is None
    assert monitor.lapse_reason(row, idea, ist("13:20"), CFG) == \
        "age (30 min after the activated alert reached the inbox at 12:50 IST)"
    # the IDEA row of the same idea lapses with the activation, also counted from detection
    idea_row = {**activated("10:00", None, "IDEA"), "event_id": "i1:IDEA"}
    assert monitor.lapse_reason(idea_row, idea, ist("13:19"), CFG) is None
    assert monitor.lapse_reason(idea_row, idea, ist("13:20"), CFG) == "age (30 min after activation)"


def test_on_time_detection_keeps_the_old_window_and_text():
    row = activated("12:31", "12:31")
    assert monitor.lapse_reason(row, active("12:31"), ist("13:00"), CFG) is None
    assert monitor.lapse_reason(row, active("12:31"), ist("13:01"), CFG) == "age (30 min after activated)"
    new_idea = activated("12:31", "12:40", "NEW_IDEA")
    assert monitor.lapse_reason(new_idea, active("12:31"), ist("13:10"), CFG) == \
        "age (30 min after the new idea alert reached the inbox at 12:40 IST)"


def test_detection_never_shortens_and_a_later_day_detection_keeps_the_bar_time():
    early = activated("12:31", "12:20")   # a received_at before the bar never shortens the window
    assert monitor.lapse_reason(early, active("12:31"), ist("13:00"), CFG) is None
    backfill = activated("12:31", "10:00", day=DAY + timedelta(days=1))
    assert monitor.lapse_reason(backfill, active("12:31"), ist("13:01"), CFG) == "age (30 min after activated)"


def test_late_detection_near_the_close_still_lapses_at_session_close():
    row = activated("15:00", "15:10")
    assert monitor.lapse_reason(row, active("15:00"), ist("15:39"), CFG) is None   # T-873: FO.close 15:40 (CAS era)
    assert monitor.lapse_reason(row, active("15:00"), ist("15:40"), CFG) == "end of session"
