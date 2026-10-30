"""T-2007: an entry alert older than the 90 s target, or whose live price is already past its entry, is labelled LATE
before it is shown (price now against the entry in the reason); the slow scan is logged with its stage timings."""
from __future__ import annotations

import logging
from datetime import datetime, timedelta

from orchestrator.ideas.entries import label_late_entries, log_late_entries
from orchestrator.ideas.lifecycle import Idea
from orchestrator.ideas.messages import LATE_DETAIL_KEY, LATE_LABEL, render
from orchestrator.ideas.series import IST

DETECTED = datetime(2026, 10, 26, 10, 37, 30, tzinfo=IST)


def _idea(idea_id: str, age_s: int) -> Idea:
    at = DETECTED - timedelta(seconds=age_s)
    idea = Idea(idea_id, "OPTION", "TATASTEEL", "BUY", "INTRADAY_OPTION", "OPTION", 4.2, at, 3.4, [4.8, 5.4],
                ["T-2007 test"], at.date(),
                contract={"tradingsymbol": "TATASTEEL26OCT170CE", "label": "TATASTEEL 170 CE", "option_type": "CE",
                          "expiry_display": "27 Oct", "strike_display": "170", "lot_size": 5500})
    idea.emit("NEW_IDEA", at, 4.2, stop=3.4, targets=[4.8, 5.4], horizon="OPTION", reasons=["T-2007 test"],
              underlying_invalidation=165.0)
    return idea


def test_late_alert_marking_age_and_price_past_entry():
    old, past, fresh = _idea("old", 150), _idea("past", 30), _idea("fresh", 30)
    prices = {"old": None, "past": 5.0, "fresh": 4.3}    # entry 4.2: 19% and 2.4% past it
    rows = label_late_entries([old, past, fresh], set(), DETECTED, 90.0, 900.0, lambda i: prices[i.idea_id], 10.0)
    assert sorted(r["idea_id"] for r in rows) == ["old", "past"]
    assert "seen 2 min after its bar closed" in old.events[0].detail[LATE_DETAIL_KEY]["reason"]
    mark = past.events[0].detail[LATE_DETAIL_KEY]
    assert mark["price_past_entry"] and mark["now_price"] == 5.0 and mark["seconds"] == 30.0
    assert "price now Rs 5 is 19% past the entry Rs 4.2" in mark["reason"]
    assert LATE_DETAIL_KEY not in fresh.events[0].detail
    first = render(past, past.events[0]).splitlines()[0]
    assert first.startswith(LATE_LABEL) and "price now Rs 5" in first


def test_without_a_chase_limit_or_quote_only_age_decides():
    past = _idea("past", 30)
    assert label_late_entries([past], set(), DETECTED, 90.0, 900.0, lambda i: 5.0) == []
    assert label_late_entries([past], set(), DETECTED, 90.0, 900.0, lambda i: None, 10.0) == []
    assert LATE_DETAIL_KEY not in past.events[0].detail


def test_late_entries_are_logged_with_the_stage_timings(caplog):
    rows = [{"idea_id": "old", "symbol": "TATASTEEL", "type": "NEW_IDEA", "seconds": 150.0, "target_seconds": 90.0,
             "reason": "seen 150 s after its bar closed (target 90 s)"}]
    with caplog.at_level(logging.WARNING):
        log_late_entries(rows, {"last_fast_pass_seconds": 61.2, "armed_lane_seconds": 12.0,
                                "screen_oldest_wait_s": 140.0}, "fast")
    line = next(r.getMessage() for r in caplog.records if r.getMessage().startswith("idea_late_entry"))
    assert "lane=fast" in line and "fast_pass_s=61.2" in line and "screen_oldest_wait_s=140.0" in line
