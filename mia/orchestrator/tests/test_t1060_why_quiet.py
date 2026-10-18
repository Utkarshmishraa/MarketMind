"""T-1060: why no alert right now, per idea family (orchestrator/why_quiet.py)."""
from __future__ import annotations

from orchestrator import why_quiet as wq


def test_each_family_says_what_was_alerted_and_what_held_the_rest_back():
    ideas = [{"family": "BREAKOUT", "entry_at": "2026-10-16T09:30:00+05:30"}] * 20 + [{"family": "PULLBACK", "entry_at": None}] * 5
    notify = ([{"family": "BREAKOUT", "idea_id": f"b{i}", "shown": 1, "reason": None} for i in range(13)]
              + [{"family": "BREAKOUT", "idea_id": f"h{i}", "shown": 0, "reason": "min_score"} for i in range(7)]
              + [{"family": "PULLBACK", "idea_id": f"p{i}", "shown": 0, "reason": "min_score"} for i in range(4)]
              + [{"family": "BREAKOUT", "idea_id": "b0", "shown": 1, "reason": None}])   # a 2nd entry event of one idea
    gates = {"PULLBACK": {"verdict": "HOLD", "code": "REGIME_INELIGIBLE", "mode": "shadow", "reason": "x"}}
    rows = {r["family"]: r for r in wq.summarize(ideas, notify, gates)}
    assert rows["BREAKOUT"]["verdict"] == "13 alerted; 7 held back (7 score below the minimum)"   # per idea, not per event
    assert rows["PULLBACK"]["verdict"] == "Nothing alerted: 4 held back (4 score below the minimum)"
    assert rows["PULLBACK"]["gate_text"] == "not proven in today's market type · shown only, not blocking"
    assert rows["BREAKOUT"]["ideas"] == 20 and rows["PULLBACK"]["held_by"] == {"min_score": 4}


def test_a_quiet_family_and_an_unreadable_store_are_stated():
    [row] = wq.summarize([{"family": "STAGED", "entry_at": None}], [], {})
    assert row["verdict"] == "Ideas found, none at an entry yet"

    class Broken:
        mode = "LIVE"

        def connect(self):
            raise OSError("disk")
    from datetime import date
    out = wq.build(Broken(), date(2026, 10, 16))
    assert out["state"] == "UNAVAILABLE" and "OSError" in out["reason"] and out["families"] == []
