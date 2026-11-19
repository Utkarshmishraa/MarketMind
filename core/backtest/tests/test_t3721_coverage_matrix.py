"""T-3721: the coverage matrix and what can be calibrated now (backtest.research.coverage). Hand-counted fixture, no store.
The old code had no committed matrix: it was a one-off script outside the repository."""
from __future__ import annotations

from backtest.research import coverage as cv

KINDS = ["index_option_calls", "index_option_puts", "multi_leg"]
CONDS = ["uptrend_day", "gap_down", "event_day"]


def alert(session, kind, family, *conds):
    return {"session": session, "kind": kind, "family": family, "conditions": set(conds)}


SESSIONS = {"2026-11-02": {"uptrend_day"}, "2026-11-03": {"uptrend_day", "gap_down"}, "2026-11-04": {"uptrend_day"},
            "2026-11-05": {"gap_down"}}
ALERTS = [alert("2026-11-02", "index_option_calls", "A", "uptrend_day"), alert("2026-11-02", "index_option_calls", "A", "uptrend_day"),
          alert("2026-11-03", "index_option_calls", "B", "uptrend_day", "gap_down"),
          alert("2026-11-04", "index_option_calls", "A", "uptrend_day"),
          alert("2026-11-05", "index_option_puts", "C", "gap_down")]


def test_cells_are_counted_by_hand_and_states_are_gap_thin_covered_or_not_seen():
    got = cv.matrix(SESSIONS, ALERTS, CONDS, KINDS)
    up = got["matrix"]["uptrend_day"]
    assert up["sessions"] == 3
    calls = up["index_option_calls"]
    assert (calls["alerts"], calls["sessions_with_alert"], calls["state"]) == (4, 3, cv.COVERED)
    assert calls["families"] == {"A": 3, "B": 1}
    assert up["index_option_puts"]["state"] == cv.GAP and up["multi_leg"]["alerts"] == 0
    gd = got["matrix"]["gap_down"]
    assert gd["sessions"] == 2 and gd["index_option_calls"]["state"] == cv.THIN          # 1 session with an alert
    assert gd["index_option_puts"]["state"] == cv.THIN and gd["index_option_puts"]["alerts"] == 1
    assert got["matrix"]["event_day"]["sessions"] == 0
    assert all(got["matrix"]["event_day"][k]["state"] == cv.NOT_SEEN for k in KINDS)     # never happened: unknown, not a gap
    assert got["sessions"] == 4 and got["label"].startswith("RESEARCH / READ-ONLY")


def test_calibratable_now_needs_a_history_to_replay_and_enough_sessions_with_the_condition():
    mx = cv.matrix(SESSIONS, ALERTS, CONDS, KINDS)
    got = cv.calibratable(mx, {"uptrend_day": 700, "gap_down": 60, "event_day": 0},
                          {"index_option_calls": "MODELLED premiums on the index's bars", "index_option_puts": "MODELLED premiums",
                           "multi_leg": None})
    cells = got["cells"]
    assert "uptrend_day | index_option_calls" not in cells                                    # covered: not a candidate
    assert cells["uptrend_day | index_option_puts"] == {"state": cv.GAP, "now": True,
                                                        "why": "700 history sessions with uptrend_day; MODELLED premiums"}
    assert cells["uptrend_day | multi_leg"]["now"] is False and "no history to replay" in cells["uptrend_day | multi_leg"]["why"]
    assert cells["gap_down | index_option_calls"]["now"] is False and "only 60 history sessions" in cells["gap_down | index_option_calls"]["why"]
    assert cells["event_day | index_option_puts"]["now"] is False and "only 0" in cells["event_day | index_option_puts"]["why"]
    assert got["calibratable_now"] == ["uptrend_day | index_option_puts"]
    assert "gap_down | index_option_puts" in got["blocked"] and "uptrend_day | index_option_puts" not in got["blocked"]
