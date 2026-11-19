"""T-4231 (live 19 Nov 2026: all eleven 'Ended' Desk rows had an empty Levels card): an ended idea's Desk row now keeps what the
idea had: its entry, its final stop with where it started (the one stop words of the Ideas card and Trades), and every target,
with 'reached' on the ones it hit. Read from the idea as stored; a fake store, fixed times, SIMULATED idea; no Kite, no orders."""
from __future__ import annotations

from ideas import desk_view
from ideas.ideas import monitor_cards
from ideas.ideas.level_check import ended_levels

TRAILED_AT = "2026-11-19T04:47:00+00:00"   # 10:17 IST
IDEA = {"idea_id": "i1", "side": "BUY", "entry": 100.0, "stop": 110.0, "targets": [120.0, 140.0, 160.0],
        "exit_state": {"initial_stop": 85.0}, "status": "TIME_EXIT",
        "events": [{"type": "NEW_IDEA", "at": "2026-11-19T04:30:00+00:00", "price": 101.0},
                   {"type": "TARGET_1_HIT", "at": TRAILED_AT, "price": 120.0},
                   {"type": "TIME_EXIT", "at": "2026-11-19T10:10:00+00:00", "price": 118.0}]}


def test_an_ended_idea_keeps_entry_final_stop_and_which_targets_it_reached():
    out = ended_levels(IDEA)
    assert out["entry"] == 101.0 and out["stop"] == 110.0
    assert out["stop_note"] == "trailed up from 85.00 at 10:17 · ended at 15:40"
    assert out["targets"] == [{"price": 120.0, "reached": True}, {"price": 140.0, "reached": False},
                              {"price": 160.0, "reached": False}]


def test_an_idea_with_no_levels_gives_none_never_zeros():
    assert ended_levels({"idea_id": "x", "events": [], "stop": 0, "targets": []}) is None


def test_the_lane_row_of_an_ended_idea_has_its_levels_card():
    row = desk_view.lane_row({"trigger_id": "t1", "symbol": "BANKNIFTY", "tradingsymbol": "BANKNIFTY26DEC62700CE", "side": "call",
                              "status": "Ended", "words": "Was ready at 13:00. Ended 15:20: target 1 was reached",
                              "at": "2026-11-19T13:00:00+05:30", "idea_id": "i1", "levels": ended_levels(IDEA)})
    levels = {x["key"]: x for x in row["case"]["levels"]}
    assert [x["key"] for x in row["case"]["levels"]] == ["entry", "stop", "t1", "t2", "t3"]   # old: []
    assert levels["entry"]["value"] == "101.00" and levels["stop"]["name"] == "Final stop"
    assert levels["stop"]["value"] == "110.00" and levels["stop"]["sub"].startswith("trailed up from 85.00 at 10:17")
    assert levels["t1"]["sub"] == "reached" and levels["t2"]["sub"] == "premium"
    assert row["case"]["why"] == ["Was ready at 13:00. Ended 15:20: target 1 was reached"]


def test_a_row_without_levels_is_as_before():
    row = desk_view.lane_row({"trigger_id": "t2", "symbol": "NIFTY", "status": "Missed", "words": "Missed: seen 5 min late",
                              "at": "2026-11-19T13:00:00+05:30", "idea_id": None})
    assert row["case"]["levels"] == []


class _Store:
    def __init__(self, ideas, fail=False):
        self.ideas, self.fail = ideas, fail

    def ideas_by_id(self, ids):
        if self.fail:
            raise OSError("store busy")
        return {i: self.ideas[i] for i in ids if i in self.ideas}


def test_the_build_stamps_levels_on_lane_and_lifecycle_rows_and_survives_an_unreadable_store():
    why = {"lane_rows": [{"idea_id": "i1"}, {"idea_id": None}, {"idea_id": "gone"}], "lifecycle_rows": [{"idea_id": "i1"}]}
    monitor_cards._stamp_ended_levels(_Store({"i1": IDEA}), why)
    assert why["lane_rows"][0]["levels"]["entry"] == 101.0 and why["lifecycle_rows"][0]["levels"]["stop"] == 110.0
    assert "levels" not in why["lane_rows"][1] and "levels" not in why["lane_rows"][2]
    broken = {"lane_rows": [{"idea_id": "i1"}]}
    monitor_cards._stamp_ended_levels(_Store({}, fail=True), broken)
    assert "levels" not in broken["lane_rows"][0]
