"""T-2877 (live 5 Nov 09:30, QPOWER PULLBACK): an ACTIVE idea the notify budget kept silent (score below the alert
minimum) had no inbox card, and the Desk read only notified ideas (/list?notified_only=true), so it was on no list.
Owner 5 Nov: every idea is listed (Ready - verified or Being tested on paper with its one reason). The Desk's session
list (session=latest&carry=true) now asks for every idea and keeps the Desk's slim events (router desk_events), so the
body stays Desk-sized; the start-up warm reads the same URL. Old code: the carry list without notified_only sent every
event's detail and notification text.

Every idea, event and price is SIMULATED; no Kite, no network, no orders."""
from __future__ import annotations

from fastapi.testclient import TestClient

from ideas import startup_warm
from ideas.api import create_app
from ideas.tests.test_runtime import make_settings
from ideas.tests.test_t927_ideas_desk_list import NOTIFIED, seed

DESK_LIST = "/api/ideas/list?mode=live&limit=400&session=latest&carry=true"


def test_the_desk_session_list_lists_silent_ideas_with_the_desk_event_shape(tmp_path):
    db = tmp_path / "orchestrator.sqlite3"
    _notified, silent = seed(db)
    with TestClient(create_app(make_settings(db, insight=False))) as client:
        resp = client.get(DESK_LIST)
    assert resp.status_code == 200, resp.text
    items = resp.json()["items"]
    ids = {i["idea_id"] for i in items}
    assert len(items) == 400 and set(silent) <= ids, "the ideas kept silent are on the Desk's list"
    quiet = next(i for i in items if i["idea_id"] == silent[0])
    assert quiet["notify"] is False and quiet["stored_status"] == "ACTIVE"   # shown status: its contract's state today
    for idea in items:                                                   # old code: full events with their texts
        assert all("message" not in e for e in idea["events"]), idea["idea_id"]
        assert set(idea["events"][0]["detail"]) <= {"stop", "targets", "reasons"}
    assert len(resp.content) < 800_000 * 400 // NOTIFIED, len(resp.content)


def test_the_start_up_warm_reads_the_desk_list_the_desk_asks_for():
    assert ("ideas", DESK_LIST) in startup_warm.DESK_READS
