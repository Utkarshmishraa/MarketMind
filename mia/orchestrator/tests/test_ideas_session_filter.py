"""MIA-T-103: ideas can be read by IST trading date (SIMULATED rows)."""
import json
from pathlib import Path

from orchestrator.ideas.store import IdeaStore


def test_ideas_filter_by_opened_session(tmp_path: Path):
    store = IdeaStore(tmp_path / "ideas.sqlite3", "LIVE")
    store.initialize()
    with store.connect() as conn:
        for idea_id, session, entry in (("a", "2026-09-30", "2026-09-30T04:00:00+00:00"),
                                        ("b", "2026-10-01", "2026-10-01T04:00:00+00:00"),
                                        ("c", "2026-10-01", "2026-10-01T05:00:00+00:00")):
            conn.execute("INSERT INTO ideas (idea_id, mode, status, opened_session, entry_at, updated_at, payload_json) "
                         "VALUES (?,?,?,?,?,?,?)", (idea_id, "LIVE", "OPEN", session, entry, entry,
                                                    json.dumps({"idea_id": idea_id, "note": "SIMULATED"})))
        conn.commit()
    assert [i["idea_id"] for i in store.ideas(session="2026-10-01")] == ["c", "b"]
    assert [i["idea_id"] for i in store.ideas(session="2026-10-01", status="OPEN", limit=1)] == ["c"]
    assert len(store.ideas()) == 3


