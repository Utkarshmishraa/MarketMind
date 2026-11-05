"""T-1185 slice 1 (spec 8.6): advisory trade levels stored apart from the fill facts.

Old code: the rule levels, levels at entry, trailed stop, trail state and the user's plan lived only inside
personal_positions.payload next to the fills, and the positions answer had no separate facts / advice. Now migration 3
copies them into personal_trade_advice (payload untouched), every save writes a new version when the advice changes,
every load path merges the newest version back (the table wins; a row without one reads its payload), and the view
carries `facts` and `advice` objects. SIMULATED positions on a fixed clock; nothing is ordered."""
from __future__ import annotations

import json
import sqlite3

from shared.observability.sqlite_migrations import migrate
from trades import trade_advice
from trades.migrations import MIGRATIONS
from trades.personal_migrations import ensure_personal_schema
from trades.tests.test_personal_trades import NOW, run, setup, sync  # noqa: F401 (fixture)


def _advice_rows(path):
    with sqlite3.connect(path) as conn:
        return conn.execute("SELECT position_id, version, basis, advice_json FROM personal_trade_advice "
                            "ORDER BY position_id, version").fetchall()


def test_migration_3_copies_the_advice_of_every_payload_and_leaves_the_payload_as_it_was(tmp_path):
    path = tmp_path / "tracker.sqlite3"
    migrate(path, MIGRATIONS[:2], foreign_keys=False)                 # a live file before T-1185
    payload = {"id": "P1", "status": "CLOSED", "avg_price": 51.0, "realised": 900.0,
               "levels": {"stop": 42.0, "targets": [60.0], "method": "staged", "config_version": "abc"},
               "levels_at_entry": {"stop": 42.0, "targets": [60.0]}, "current_stop": 45.5,
               "trail_state": {"peak": 58.0}, "user_plan": {"stop": 44.0, "targets": [62.0]}}
    raw = json.dumps(payload, sort_keys=True)
    with sqlite3.connect(path) as conn:
        conn.execute("INSERT INTO personal_positions VALUES ('P1', 'NFO|X|NRML', 'CLOSED', NULL, "
                     "'2026-10-20T04:00:00+00:00', '2026-10-20T06:00:00+00:00', '2026-10-20T06:00:00+00:00', ?)", (raw,))
    assert ensure_personal_schema(path).applied == [3, 4, 5, 6, 7, 8, 9]   # 4-5: indexes (T-2125, T-2130); 6: kept day nets (T-2113); 7: idea matches (T-2512); 8: day best points (T-993); 9: idea entry (T-2928)
    rows = _advice_rows(path)
    assert [(r[0], r[1], r[2]) for r in rows] == [("P1", 1, trade_advice.MIGRATED)]
    assert json.loads(rows[0][3]) == trade_advice.advice_of(payload)
    with sqlite3.connect(path) as conn:
        assert conn.execute("SELECT payload FROM personal_positions").fetchone()[0] == raw   # history untouched


def test_fill_facts_do_not_change_when_the_advice_does_and_the_table_wins(setup):
    tracker, upstream, repo = setup
    run(sync(upstream, tracker, NOW))
    before = tracker.positions(NOW)["items"][0]
    assert before["facts"]["avg_price"] == before["avg_price"] and before["advice"]["levels"]["stop"] == 42.0
    other = {**{k: before["advice"][k] for k in trade_advice.ADVICE_KEYS},
             "levels": {**before["advice"]["levels"], "stop": 30.0, "targets": [90.0]}, "current_stop": 31.0,
             "user_plan": {"stop": 29.0, "targets": [95.0]}}
    with repo.connect() as conn:                                      # a new advice version only (payload unchanged)
        assert trade_advice.record(conn, {"id": before["id"], **other}, NOW.isoformat())
    after = tracker.positions(NOW)["items"][0]
    assert after["advice"]["current_stop"] == 31.0 and after["advice"]["levels"]["stop"] == 30.0   # the table wins
    assert after["facts"] == before["facts"]                          # no fill or P&L field depends on a level


def test_a_save_writes_a_version_only_when_the_advice_changes_and_an_old_row_reads_the_same(setup):
    tracker, upstream, repo = setup
    run(sync(upstream, tracker, NOW))
    first = tracker.positions(NOW)["items"][0]
    versions = len(_advice_rows(repo.database_path))
    run(sync(upstream, tracker, NOW))                                 # same advice: no new version
    assert len(_advice_rows(repo.database_path)) == versions
    with repo.connect() as conn:                                      # a legacy row: payload only, no advice table row
        conn.execute("DELETE FROM personal_trade_advice")
    legacy = tracker.positions(NOW)["items"][0]
    assert {k: legacy[k] for k in ("facts", "advice", "levels")} == \
        {k: first[k] for k in ("facts", "advice", "levels")}
