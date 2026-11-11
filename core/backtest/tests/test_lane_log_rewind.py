"""Owner 12 Nov 2026 (tuning loop): a replay of a session whose live lane decisions the copied store already holds must
start with none of that day's decisions. Root cause of the 9 and 11 Nov replays' FAIL (329 of 383 expected triggers
MISSED on 11 Nov): run_day.rewind kept option_lane_log, so the lane found every trigger already decided and wrote
nothing. Fails on the code before (the day's rows survived the rewind). A store copy on tmp_path, fixed instants."""
from __future__ import annotations

from datetime import date, datetime

import shared.session
from backtest.sandbox import run_day
from ideas.ideas.store import IdeaStore

IST = shared.session.IST
DAY = date(2026, 11, 11)
OPEN = datetime(2026, 11, 11, 9, 15, tzinfo=IST)


def _log(conn, session: str, trigger: str) -> None:
    conn.execute("INSERT INTO option_lane_log (mode, session, trigger_id, state, words, source, family, symbol, side,"
                 " bar_close_at, fired_at, delay_s) VALUES ('LIVE', ?, ?, 'ALERTED', 'Alert sent', 'index', 'F', 'NIFTY',"
                 " 'CE', ?, ?, 5)", (session, trigger, f"{session}T10:00:00+05:30", f"{session}T10:00:05+05:30"))


def test_the_days_lane_decisions_go_and_earlier_days_stay(tmp_path):
    db = tmp_path / "orchestrator.sqlite3"
    store = IdeaStore(db, "LIVE")
    store.initialize()
    with store.connect() as conn:
        _log(conn, "2026-11-10", "old")
        _log(conn, "2026-11-11", "today")
    report = run_day.rewind(db, DAY, OPEN)
    assert report["deleted"]["option_lane_log"] == 1
    with store.connect() as conn:
        assert [r[0] for r in conn.execute("SELECT trigger_id FROM option_lane_log")] == ["old"]
        # the append-only guard is back after the rewind
        assert conn.execute("SELECT 1 FROM sqlite_master WHERE type='trigger' AND name='option_lane_log_no_update'"
                            ).fetchone()
