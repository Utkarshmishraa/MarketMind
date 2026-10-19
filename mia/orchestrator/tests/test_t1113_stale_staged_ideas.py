from datetime import date, datetime

from orchestrator.ideas.lifecycle import Idea
from orchestrator.ideas.service import expired_staged_ideas
from orchestrator.ideas.series import IST
from orchestrator.ideas.store import IdeaStore
from orchestrator.ideas.simulate import session_close_at


def idea(idea_id, opened, status, family="STAGED_BREAKOUT"):
    entry_at = datetime.combine(opened, datetime.min.time(), IST).replace(hour=10)
    return Idea(idea_id=idea_id, kind="OPTION", symbol="ADANIENT", side="BUY", family=family,
                horizon="OPTION", entry=0.0, entry_at=entry_at, stop=0.0, targets=[], reasons=[],
                opened_session=opened, status=status,
                contract={"label": "ADANIENT OCT 2650 CE", "tradingsymbol": "ADANIENT OCT 2650 CE"})


def test_previous_session_untriggered_staged_ideas_expire_at_their_close(tmp_path):
    store = IdeaStore(tmp_path / "ideas.sqlite3", "REPLAY")
    store.initialize()
    friday = date(2026, 10, 16)
    monday = date(2026, 10, 19)
    now = datetime(2026, 10, 19, 9, 20, tzinfo=IST)
    store.save_ideas([
        idea("old-pending", friday, "PENDING"),
        idea("old-watch-only", friday, "WATCH_ONLY", "STAGED_BREAKDOWN"),
        idea("old-active", friday, "ACTIVE"),
        idea("old-equity", friday, "PENDING", "BREAKOUT"),
        idea("today-pending", monday, "PENDING"),
    ], detected_at=now)

    assert expired_staged_ideas(store, datetime(2026, 10, 16, 15, 34, tzinfo=IST)) == []
    expired = expired_staged_ideas(store, now)
    assert {row.idea_id for row in expired} == {"old-pending", "old-watch-only"}
    assert all(row.status == "EXPIRED" for row in expired)
    assert all(row.events[-1].type == "IDEA_EXPIRED" for row in expired)
    assert all(row.events[-1].at == session_close_at(friday) for row in expired)

    store.save_ideas(expired, detected_at=now, live_session=monday)
    rows = {row["idea_id"]: row for row in store.ideas(limit=20, events="full")}
    assert rows["old-pending"]["status"] == "EXPIRED"
    assert rows["old-pending"]["events"][-1]["type"] == "IDEA_EXPIRED"
    assert rows["old-active"]["status"] == "ACTIVE"
    assert rows["old-equity"]["status"] == "PENDING"
    assert rows["today-pending"]["status"] == "PENDING"
    assert expired_staged_ideas(store, now) == []
