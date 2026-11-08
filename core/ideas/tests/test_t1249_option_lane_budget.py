"""T-1249: option ideas found hours late after midday (live 21 Oct 2026: TATASTEEL entry bar 10:45 saved 13:27, as if
fresh). An entry saved more than ``latency_target_s`` (the T-267 timeliness target) after its bar closed is labelled
LATE, never suppressed.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from ideas.ideas.lifecycle import Idea
from ideas.ideas.messages import LATE_DETAIL_KEY, LATE_LABEL, render
from ideas.ideas.series import IST
from ideas.ideas.entries import label_late_entries

UTC = timezone.utc


def _option_idea(bar_close: datetime) -> Idea:
    idea = Idea("t1249", "OPTION", "TATASTEEL", "BUY", "INTRADAY_OPTION", "OPTION", 4.2, bar_close, 3.4,
                [4.8, 5.4], ["T-1249 test"], bar_close.date(),
                contract={"tradingsymbol": "TATASTEEL26OCT170CE", "label": "TATASTEEL 170 CE", "option_type": "CE",
                          "expiry_display": "27 Oct", "strike_display": "170", "lot_size": 5500})
    idea.emit("NEW_IDEA", bar_close, 4.2, stop=3.4, targets=[4.8, 5.4], horizon="OPTION", reasons=["T-1249 test"],
              underlying_invalidation=165.0)
    return idea


def test_option_lane_budget_a_late_entry_is_labelled_late_and_kept():
    close = datetime(2026, 10, 21, 10, 50, tzinfo=IST)            # TATASTEEL: 10:45 bar, closed 10:50
    late, fresh, known = _option_idea(close), _option_idea(close), _option_idea(close)
    on_time = _option_idea(datetime(2026, 10, 21, 13, 26, tzinfo=IST))
    detected = datetime(2026, 10, 21, 13, 27, tzinfo=IST)          # saved 13:27 (live 21 Oct)
    rows = label_late_entries([late, on_time], set(), detected, 90.0)
    assert [r["symbol"] for r in rows] == ["TATASTEEL"] and rows[0]["seconds"] == 9420.0
    mark = late.events[0].detail[LATE_DETAIL_KEY]
    assert mark["target_seconds"] == 90.0 and "157 min after its bar closed" in mark["reason"]
    assert LATE_DETAIL_KEY not in on_time.events[0].detail        # 60 s: inside the target, not late
    # an event already stored is never re-labelled; a past-day event is a replay, not a late live entry
    assert label_late_entries([known], {known.events[0].event_id}, detected, 90.0) == []
    assert label_late_entries([fresh], set(), detected + timedelta(days=1), 90.0) == []
    text = render(late, late.events[0])
    assert text.splitlines()[0].startswith(LATE_LABEL) and "Check the live price" in text
    assert LATE_LABEL not in render(on_time, on_time.events[0])
