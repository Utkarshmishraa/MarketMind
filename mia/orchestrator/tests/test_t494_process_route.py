"""T-494 (live 24 Oct: idea_process_journal 0 rows): journal.add_process_entry had no caller outside the tests, so the
user's process notes could never be written. POST /api/orchestrator/ideas/{idea_id}/process is that writer; the note is
read back through journal.load (the session journal's read side). Fails on the old code: the route did not exist (404
for every idea, nothing written)."""
import sqlite3

from orchestrator.ideas import journal
from orchestrator.tests.test_monitor_links import client, make_idea  # noqa: F401  (fixture)


def _rows(store):
    with sqlite3.connect(store.database_path) as conn:
        return conn.execute("SELECT idea_id, followed_plan, rule_broken, failure_code, note FROM idea_process_journal"
                            ).fetchall()


def test_process_note_is_written_and_read_back(client):
    c, store, _ = client
    store.save_ideas([make_idea("a", "X26OCT100CE", 1)])
    r = c.post("/api/orchestrator/ideas/a/process",
               json={"followed_plan": False, "rule_broken": "entered late", "failure_code": "LATE_ENTRY_CHASE",
                     "note": "SIMULATED process note"})
    assert r.status_code == 200, r.text
    assert r.json()["entry_id"] and r.json()["failure_code"] == "LATE_ENTRY_CHASE"
    assert _rows(store) == [("a", 0, "entered late", "LATE_ENTRY_CHASE", "SIMULATED process note")]
    process = journal.load(store, ["a"])["a"]["process"]
    assert [p["note"] for p in process] == ["SIMULATED process note"]


def test_process_note_outside_the_vocabulary_is_422_and_not_written(client):
    c, store, _ = client
    store.save_ideas([make_idea("a", "X26OCT100CE", 1)])
    bad_code = c.post("/api/orchestrator/ideas/a/process", json={"failure_code": "BAD_LUCK"})
    no_rule = c.post("/api/orchestrator/ideas/a/process", json={"followed_plan": False})
    assert bad_code.status_code == 422 and "failure_code" in bad_code.json()["detail"]
    assert no_rule.status_code == 422 and "rule" in no_rule.json()["detail"]
    assert _rows(store) == []


def test_t1039_a_lesson_is_live_only_and_shows_in_the_session_outcomes_row(client):
    """T-1039 (AT-5): the route took any ``mode``, so a replay idea could get a lesson in the owner's live record."""
    from orchestrator import session_outcomes
    c, store, _ = client
    store.save_ideas([make_idea("a", "X26OCT100CE", 1)])
    for mode in ("replay", "simulated"):
        r = c.post(f"/api/orchestrator/ideas/a/process?mode={mode}", json={"note": "SIMULATED replay lesson"})
        assert r.status_code == 409 and "live ideas only" in r.json()["detail"]
    assert _rows(store) == []
    assert c.post("/api/orchestrator/ideas/a/process?mode=live",
                  json={"failure_code": "IV_CRUSH", "note": "SIMULATED lesson"}).status_code == 200
    row = session_outcomes._record(journal.load(store, ["a"])["a"], None)
    assert (row["process"]["failure_code"], row["process"]["note"], row["process_entries"]) == (
        "IV_CRUSH", "SIMULATED lesson", 1)


def test_process_note_for_an_unknown_idea_is_404(client):
    c, store, _ = client
    assert c.post("/api/orchestrator/ideas/nope/process", json={"note": "SIMULATED"}).status_code == 404
    assert _rows(store) == []
