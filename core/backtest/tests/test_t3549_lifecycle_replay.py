"""T-3549 (owner 14 Nov 2026): a recorded day's alert lifecycle replays with the live rule over its Desk verdict log
(backtest/sandbox/lifecycle_replay.py), and the day snapshot keeps that log. SIMULATED rows, a real ideas store, fixed
instants. Fails on the code before T-3549 (no lifecycle, no replay of it, the verdict log not in the snapshot)."""
from __future__ import annotations

from datetime import date

from backtest.sandbox import day_snapshot, lifecycle_replay
from ideas.ideas.store import IdeaStore

DAY = date(2026, 11, 16)
CFG = {"confirm_passes": 2, "confirm_seconds": 10.0, "confirm_lane": True, "error": None}


def _log(store, rows):
    with store.connect() as conn:
        conn.executemany("INSERT INTO card_verdict_log (session, idea_id, event_id, symbol, label, at, verdict,"
                         " failing_check, reason) VALUES (?,?,?,?,?,?,?,?,?)", rows)


def test_a_recorded_day_replays_its_lifecycle_and_compares_with_the_live_record(tmp_path):
    store = IdeaStore(tmp_path / "orchestrator.sqlite3", "LIVE")
    store.initialize()
    s = DAY.isoformat()
    _log(store, [(s, "I-A", "e1", "SBIN", "SBIN 800 CE", f"{s}T10:02:00+05:30", "TAKE", "take", "Risk checks pass"),
                 (s, "I-A", "e1", "SBIN", "SBIN 800 CE", f"{s}T10:08:00+05:30", "WATCH", "stopped",
                  "Premium 7.50 is through the stop 8.00"),
                 (s, "I-B", "e2", "TCS", "TCS 4000 CE", f"{s}T11:00:00+05:30", "TAKE", "take", "Risk checks pass"),
                 (s, "I-B", "e2", "TCS", "TCS 4000 CE", f"{s}T11:00:04+05:30", "WATCH", "no_price", "No live quote")])
    with store.connect() as conn:   # the live lifecycle sounded I-A at 10:02:10 (the store the day was recorded in)
        conn.execute("INSERT INTO alert_updates (session, idea_id, alert_id, at, state, reason, grp, words, producer)"
                     " VALUES (?,?,?,?,?,?,?,?,?)", (s, "I-A", "a1", f"{s}T10:02:10+05:30", "READY", "", "take", "x", "LIFECYCLE"))
    out = lifecycle_replay.block(tmp_path / "orchestrator.sqlite3", DAY, CFG)
    assert out["state"] == "OK" and out["label"].startswith("RECONSTRUCTED")
    assert out["counts"] == {"ideas": 2, "sent": 1, "no_longer_takeable_after_send": 1, "never_confirmed": 1}
    a = next(i for i in out["ideas"] if i["idea_id"] == "I-A")
    assert a["sent_at"].startswith(f"{s}T10:02:10") and a["live_sent_at"].startswith(f"{s}T10:02:10")
    assert [u["state"] for u in a["updates"]] == ["READY", "NO_LONGER_TAKEABLE", "EXPIRED"]
    assert out["live_compare"] == {"live_sent": 1, "same_send": 1, "replay_only": [], "live_only": []}
    assert any("No longer takeable since 10:08" in line for line in lifecycle_replay.lines(out))


def test_a_store_without_the_verdict_log_says_so(tmp_path):
    import sqlite3
    path = tmp_path / "empty.sqlite3"
    sqlite3.connect(path).close()
    assert lifecycle_replay.block(path, DAY, CFG)["state"] == "UNAVAILABLE"


def test_the_day_snapshot_keeps_the_verdict_log_and_the_lifecycle():
    tables = {t[0] for t in day_snapshot.ORCH_TABLES}
    assert {"card_verdict_log", "alert_lifecycle", "alert_updates"} <= tables
