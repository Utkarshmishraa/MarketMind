"""T-1760: ONE list of statuses that end a carried idea, shared by the decisions carry view and the Desk.

Root cause (batch 2 review, finding 6): store.ideas(carry_open) used IDEA_TERMINAL_STATUS (4 statuses) while the Desk's
carryFacts had its own CARRY_ENDED (12), so /ideas?session=latest&carry=true sent carried rows the Desk then hid. Now
both read mia/config/idea_carry.json, and the route also drops a carried idea whose SHOWN status ended (its contract
EXPIRED). SIMULATED ideas on a fixed Saturday clock; no Kite, nothing live."""
from __future__ import annotations

import json
import re
from pathlib import Path

from fastapi.testclient import TestClient

from orchestrator.api import create_app
from orchestrator.ideas import store as store_mod
from orchestrator.tests import test_t1723_session_ideas_and_history_view as t1723
from orchestrator.tests.test_runtime import make_settings
from orchestrator.tests.test_t1723_session_ideas_and_history_view import FRI, THU, saturday  # noqa: F401 (fixture)

MIA = Path(__file__).resolve().parents[2]
ROWS = t1723.ROWS + [("thu-stopped", THU, "STOP_HIT"), ("thu-lapsed", THU, "LAPSED")]


def test_one_list_for_the_server_and_the_desk():
    shared = set(json.loads((MIA / "config" / "idea_carry.json").read_text(encoding="utf-8"))["ended"])
    assert store_mod.CARRY_ENDED == shared and store_mod.IDEA_TERMINAL_STATUS <= shared
    desk = (MIA / "web" / "lib" / "desk-logic" / "desk-model.js").read_text(encoding="utf-8")
    assert "const CARRY_ENDED = new Set(require('../../../config/idea_carry.json').ended);" in desk
    assert not re.search(r"CARRY_ENDED = new Set\(\[", desk)        # no second copy of the list in the browser


def test_carry_leaves_out_every_ended_status(tmp_path, saturday, monkeypatch):
    monkeypatch.setattr(t1723, "ROWS", ROWS)
    store = t1723._seed_ideas(tmp_path / "o.sqlite3")
    carried = t1723._ids(store.ideas(session="latest", carry_open=True))
    assert carried == ["fri-active", "fri-expired", "thu-active"]       # old code: thu-lapsed and thu-stopped too


def test_the_route_drops_a_carried_idea_whose_shown_status_ended(tmp_path, saturday, monkeypatch):
    monkeypatch.setattr(t1723, "ROWS", ROWS)
    db = tmp_path / "o.sqlite3"
    t1723._seed_ideas(db)
    from orchestrator import contract_validity

    def check(contract, rows, today):     # Thursday's contract has expired by Saturday; the others are fine
        expired = contract and contract.get("tradingsymbol") == "X26OCT1101CE"
        return {"state": contract_validity.EXPIRED if expired else contract_validity.VALID, "reason": "SIMULATED"}
    monkeypatch.setattr(contract_validity, "contract_check", check)
    with TestClient(create_app(make_settings(db, insight=False))) as c:
        body = c.get(t1723.IDEAS, params={"mode": "live", "session": "latest", "carry": "true", "limit": 400}).json()
    ids = t1723._ids(body["items"])
    assert "thu-active" not in ids                                       # carried, but its contract EXPIRED: ended
    assert ids == ["fri-active", "fri-expired"]                          # the session's own rows always stay


def test_a_carried_idea_that_ended_in_the_session_stays(tmp_path, saturday, monkeypatch):
    """T-1752: the Desk flips to /ideas?session=latest&carry=true; an earlier idea that ended IN the latest session
    (its stop hit on Friday) stays on the list, as on the undated list the Desk read before, so today's decided rows
    and the Finished lane keep its stage. Old code: dropped as ended, so the Desk lost it."""
    monkeypatch.setattr(t1723, "ROWS", ROWS)
    db = tmp_path / "o.sqlite3"
    store = t1723._seed_ideas(db)
    friday = "2026-10-23T11:05:00+05:30"
    with store.connect() as conn:
        conn.execute("UPDATE ideas SET updated_at=? WHERE idea_id='thu-stopped'", (friday,))
        conn.execute("INSERT INTO idea_events (event_id, idea_id, mode, type, at, price, detail_json, message)"
                     " VALUES ('thu-stopped-e1', 'thu-stopped', 'LIVE', 'STOP_HIT', ?, 8.0, ?, 'SIMULATED')",
                     (friday, json.dumps({"stop": 8.0})))
    assert t1723._ids(store.ideas(session="latest", carry_open=True)) == [
        "fri-active", "fri-expired", "thu-active", "thu-stopped"]                 # thu-lapsed ended Thursday: out
    with TestClient(create_app(make_settings(db, insight=False))) as c:
        body = c.get(t1723.IDEAS, params={"mode": "live", "session": "latest", "carry": "true", "limit": 400}).json()
    ids = t1723._ids(body["items"])
    assert "thu-stopped" in ids and "thu-lapsed" not in ids
