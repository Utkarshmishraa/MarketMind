"""T-1657: GET /api/orchestrator/ideas/{idea_id}/process gives the Desk's process-note form the idea's saved notes and
the vocabulary a note may use (journal.process_vocabulary: the fixed 05 §11.4 failure codes and the text limits the
writer enforces), so the form never keeps its own copy. Fails on the old code: there was no GET route (405), so the
Desk could neither list the allowed failure reasons nor show the notes back."""
from orchestrator.ideas import journal
from orchestrator.tests.test_monitor_links import client, make_idea  # noqa: F401  (fixture)


def test_process_read_gives_vocabulary_and_saved_notes(client):
    c, store, _ = client
    store.save_ideas([make_idea("a", "X26OCT100CE", 1)])
    empty = c.get("/api/orchestrator/ideas/a/process")
    assert empty.status_code == 200, empty.text
    assert empty.json()["notes"] == []
    assert empty.json()["failure_codes"] == list(journal.FAILURE_CODES)
    assert empty.json()["limits"] == {"rule_broken": 128, "note": journal.NOTE_MAX, "mood": journal.TAG_MAX}
    c.post("/api/orchestrator/ideas/a/process", json={"followed_plan": True, "note": "SIMULATED first"})
    c.post("/api/orchestrator/ideas/a/process", json={"failure_code": "IV_CRUSH", "note": "SIMULATED second"})
    notes = c.get("/api/orchestrator/ideas/a/process").json()["notes"]
    assert [(n["note"], n["followed_plan"], n["failure_code"]) for n in notes] == [
        ("SIMULATED first", True, None), ("SIMULATED second", None, "IV_CRUSH")]


def test_process_limits_are_the_ones_the_writer_enforces(client):
    c, store, _ = client
    store.save_ideas([make_idea("a", "X26OCT100CE", 1)])
    limit = c.get("/api/orchestrator/ideas/a/process").json()["limits"]["mood"]
    assert c.post("/api/orchestrator/ideas/a/process", json={"mood": "x" * limit}).status_code == 200
    assert c.post("/api/orchestrator/ideas/a/process", json={"mood": "x" * (limit + 1)}).status_code == 422


def test_process_read_for_an_unknown_idea_is_404(client):
    c, _, _ = client
    assert c.get("/api/orchestrator/ideas/nope/process").status_code == 404
