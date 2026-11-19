"""T-3765: the opportunity board ranking and its half-hourly record (ideas.opportunities). Fixtures only; no store, no clock.
The old code had no such ranking: nothing ordered every instrument by measured setup quality."""
from __future__ import annotations

from ideas import opportunities as op


def row(name, grade, dist, family="F1", gate=None):
    return {"name": name, "family": family, "grade": grade, "distance_pct": dist, "failing_gate": gate}


ROWS = [row("NOEDGE_NEAR", "NO EDGE", 0.05), row("SMALL_FAR", "SMALL EDGE", 2.0), row("SMALL_NEAR", "SMALL EDGE", 0.2),
        row("PROVEN_FAR", "PROVEN", 3.0), row("UNTESTED", "NOT TESTED", 0.1), row("NOGRADE", None, 0.3),
        row("SMALL_UNREAD", "SMALL EDGE", None), row("PROVEN_NEG", "PROVEN", -0.4)]


def test_grade_first_then_distance_to_the_trigger_then_name():
    board = op.rank(ROWS)
    assert [r["name"] for r in board["ranked"]] == ["PROVEN_NEG", "PROVEN_FAR", "SMALL_NEAR", "SMALL_FAR", "SMALL_UNREAD"]
    assert [r["name"] for r in board["unproven"]] == ["UNTESTED", "NOGRADE", "NOEDGE_NEAR"]
    assert board["unproven"][1]["grade"] == "NOT TESTED"              # no grade is never read as an edge
    assert all(r["section"] == "unproven" for r in board["unproven"])


def test_a_no_edge_row_is_never_above_a_small_edge_row_whatever_its_distance():
    board = op.rank(ROWS)
    flat = [*board["ranked"], *board["unproven"]]
    last_small = max(i for i, r in enumerate(flat) if r["grade"] == "SMALL EDGE")
    first_none = min(i for i, r in enumerate(flat) if r["grade"] == "NO EDGE")
    assert last_small < first_none


def test_near_means_a_verified_family_within_the_band_and_otherwise_the_board_points_to_the_silence_card():
    board = op.rank(ROWS)
    assert board["near"] == ["PROVEN_NEG", "SMALL_NEAR"] and board["silence"] is None
    quiet = op.rank([row("A", "NO EDGE", 0.0), row("B", "SMALL EDGE", 4.0), row("C", "NOT TESTED", 0.1)])
    assert quiet["near"] == [] and "silence card" in quiet["silence"]
    assert op.rank([])["silence"] == op.SILENCE_WORDS and op.rank([])["ranked"] == []
    assert op.LABEL.startswith("DECISION SUPPORT")


def test_why_not_names_the_failing_gate_and_the_distance():
    assert op.why_not(row("X", "SMALL EDGE", -0.37, gate="volume below its usual")) == "volume below its usual; 0.37% from its trigger"
    assert op.why_not(row("X", "SMALL EDGE", None, gate="trend not aligned")) == "trend not aligned"
    assert op.why_not(row("X", "SMALL EDGE", 0.1)) is None


def test_the_half_hourly_top_ten_is_graded_by_who_alerted_afterwards():
    board = op.rank([row(f"S{i}", "SMALL EDGE", i / 10) for i in range(12)])
    snap1, snap2 = op.top_snapshot(board, "2026-11-20T10:00:00+05:30"), op.top_snapshot(board, "2026-11-20T10:30:00+05:30")
    assert len(snap1["names"]) == 10 and snap1["names"][0] == {"name": "S0", "family": "F1", "grade": "SMALL EDGE"}
    alerts = [{"name": "S1", "at": "2026-11-20T10:20:00+05:30", "outcome": "T1"}, {"name": "S3", "at": "2026-11-20T10:45:00+05:30"},
              {"name": "S11", "at": "2026-11-20T11:00:00+05:30"}]            # S11 was not in the top ten
    got = op.grade_snapshots([snap1, snap2], alerts)
    first, second = got["snapshots"]
    assert first["alerted"] == 2 and first["not_alerted"] == [f"S{i}" for i in (0, 2, 4, 5, 6, 7, 8, 9)]
    assert first["outcomes"] == {"S1": "T1"}
    assert second["alerted"] == 1 and "S1" in second["not_alerted"]          # S1 alerted before the second snapshot
    assert (got["ranked"], got["alerted"]) == (20, 3) and got["line"] == "3 of 20 ranked names alerted later the same session"
    assert op.grade_snapshots([], [])["line"] == "no ranking stored yet"
