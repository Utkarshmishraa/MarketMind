"""T-1723 (from T-1698): the Desk / Charts list reads, measured live Sat 24 Oct 2026 (GET only):
/ideas?mode=live&limit=400&notified_only=true 851 KB (400 ideas of 22 + 23 Oct) and /inbox?mode=live&limit=200 379 KB,
most fields unused by their readers. Server side only (the web lists flip later, with t1510-desk-list):
1. /ideas?session=latest (the newest stored session up to today IST, so the dataset URL never names a date) and
   &carry=true (plus the earlier sessions' ideas that have not ended, the Desk's carried rows);
2. /inbox?view=history: only the fields the Desk history lane and the Charts Finished lane read (router.HISTORY_VIEW).
Existing callers keep their shapes. Every idea, row and price is SIMULATED; no Kite, no network, no orders."""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from orchestrator import clock as clk
from orchestrator.api import create_app
from orchestrator.ideas import read_views
from orchestrator.ideas.series import IST
from orchestrator.ideas.store import IdeaStore
from orchestrator.tests.test_runtime import make_settings
from orchestrator.tests.test_t566_inbox_diet import INBOX, client, seed  # noqa: F401 (fixture)

IDEAS = "/api/orchestrator/ideas"
THU, FRI, SAT, MON = date(2026, 10, 22), date(2026, 10, 23), date(2026, 10, 24), date(2026, 10, 26)
ROWS = [("thu-closed", THU, "CLOSED"), ("thu-active", THU, "ACTIVE"), ("thu-cancelled", THU, "CANCELLED"),
        ("fri-active", FRI, "ACTIVE"), ("fri-expired", FRI, "EXPIRED"), ("mon-future", MON, "ACTIVE")]


def _seed_ideas(db) -> IdeaStore:
    store = IdeaStore(db, "LIVE")
    store.initialize()
    with store.connect() as conn:
        for n, (idea_id, day, status) in enumerate(ROWS):
            when = datetime.combine(day, datetime.min.time(), IST) + timedelta(hours=10, minutes=n)
            payload = {"idea_id": idea_id, "kind": "OPTION", "symbol": "X", "side": "BUY", "family": "STAGED_BREAKOUT",
                       "horizon": "OPTION", "entry": 10.0, "entry_at": when.isoformat(), "stop": 8.0, "targets": [11.0],
                       "reasons": ["SIMULATED"], "opened_session": day.isoformat(), "status": status,
                       "contract": {"tradingsymbol": f"X26OCT{1100 + n}CE", "instrument_token": 9000 + n,
                                    "underlying": "X", "expiry": "2099-12-31", "option_type": "CE", "lot_size": 100}}
            conn.execute("INSERT INTO ideas (idea_id, mode, kind, symbol, side, family, horizon, status, opened_session,"
                         " entry_at, updated_at, payload_json) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                         (idea_id, "LIVE", "OPTION", "X", "BUY", "STAGED_BREAKOUT", "OPTION", status, day.isoformat(),
                          when.isoformat(), when.isoformat(), json.dumps(payload)))
            conn.execute("INSERT INTO idea_events (event_id, idea_id, mode, type, at, price, detail_json, message)"
                         " VALUES (?,?,?,?,?,?,?,?)", (f"{idea_id}-e0", idea_id, "LIVE", "IDEA", when.isoformat(), 10.0,
                                                       json.dumps({"stop": 8.0}), "SIMULATED"))
    return store


@pytest.fixture
def saturday():
    """A fixed Saturday clock (24 Oct 13:00 IST): the latest session with ideas is Friday."""
    with clk.use(clk.ManualClock(datetime(2026, 10, 24, 13, 0, tzinfo=IST))):
        yield


def _ids(items) -> list[str]:
    return sorted(i["idea_id"] for i in items)


def test_store_reads_the_latest_session_and_carries_open_ideas(tmp_path, saturday):
    store = _seed_ideas(tmp_path / "o.sqlite3")
    assert store.resolve_session("latest") == FRI.isoformat()          # Monday's row is after today: never "latest"
    assert _ids(store.ideas(session="latest")) == ["fri-active", "fri-expired"]
    assert _ids(store.ideas(session="latest", carry_open=True)) == ["fri-active", "fri-expired", "thu-active"]
    assert _ids(store.ideas(session=THU.isoformat(), carry_open=True)) == ["thu-active", "thu-cancelled", "thu-closed"]
    assert len(store.ideas()) == len(ROWS)                              # no session: unchanged


def test_store_latest_with_no_stored_idea_is_empty(tmp_path, saturday):
    store = IdeaStore(tmp_path / "o.sqlite3", "LIVE")
    store.initialize()
    assert store.resolve_session("latest") is None and store.ideas(session="latest", carry_open=True) == []


def test_ideas_route_session_latest_and_carry(tmp_path, saturday):
    db = tmp_path / "o.sqlite3"
    _seed_ideas(db)
    with TestClient(create_app(make_settings(db, insight=False))) as c:
        latest = c.get(IDEAS, params={"mode": "live", "session": "latest", "carry": "true", "limit": 400})
        dated = c.get(IDEAS, params={"mode": "live", "session": FRI.isoformat(), "limit": 400})
        everything = c.get(IDEAS, params={"mode": "live", "limit": 400})
        bad = [c.get(IDEAS, params={"mode": "live", "session": s}).status_code for s in ("today", "2026-13-40")]
    assert latest.status_code == 200, latest.text                     # old code: 422 (session had to be a date)
    assert _ids(latest.json()["items"]) == ["fri-active", "fri-expired", "thu-active"]
    assert _ids(dated.json()["items"]) == ["fri-active", "fri-expired"]   # an explicit date reads as before
    assert len(everything.json()["items"]) == len(ROWS)
    assert bad == [422, 422]
    shared = {i["idea_id"]: i for i in everything.json()["items"]}
    for item in latest.json()["items"]:                                 # the same item shape as the whole list
        assert set(item) == set(shared[item["idea_id"]])


def test_inbox_history_view_keeps_every_field_its_readers_use_and_is_smaller(client):
    c, store = client
    decided, pending = seed(store, lapsed=40, pending=5, rejected=10)
    listed = c.get(INBOX, params={"mode": "live", "limit": 200})
    lean = c.get(INBOX, params={"mode": "live", "limit": 200, "view": "history"})
    assert lean.status_code == 200, lean.text                          # old code: 422 (no such view)
    body, ref = lean.json(), listed.json()
    print(f"T-1723 /inbox list {len(listed.content)} B -> view=history {len(lean.content)} B")
    assert body["view"] == "history" and ref["view"] == "list"
    assert body["counts"] == ref["counts"] and body["pending_by_segment"] == ref["pending_by_segment"]
    assert [i["event_id"] for i in body["items"]] == [i["event_id"] for i in ref["items"]]
    # live GET copy, Sat 24 Oct (200 rows): 379,288 -> 216,873 B; the fixture's long messages stay (the case file
    # reads them), so its cut is smaller
    assert len(lean.content) < 0.75 * len(listed.content), (len(lean.content), len(listed.content))
    for row, full in zip(body["items"], ref["items"]):
        if full["event_id"] in pending:   # T-1964: an actionable row gets the light shape here (test below)
            assert "liquidity" not in row
            row = {k: v for k, v in row.items() if k != "risk_gate"}
            full = {k: v for k, v in full.items() if k not in ("risk_gate", "liquidity")}
        assert row == read_views.project(full, read_views.HISTORY_VIEW)
        for key in ("status", "category", "event_at", "received_at", "title", "symbol", "source"):
            assert row.get(key) == full.get(key), key
        assert row["payload"]["contract"] == full["payload"]["contract"]
        assert row["payload"]["detail"]["stop"] == 8.0 and row["payload"]["detail"]["targets"] == [11.0, 12.0, 13.0]
        assert row["payload"]["event_type"] == full["payload"]["event_type"]
        assert set(row["payload"].get("backtest_gate") or {}) <= {"family"}
        assert "approval" not in row and "backtest" not in row and "history" not in row
        for check in (row.get("risk_gate") or {}).get("checks") or []:
            assert set(check) <= {"name", "limit", "status"}
        if full.get("decided_at"):
            assert row["decided_at"] == full["decided_at"] and row["decision_note"] == full["decision_note"]


def test_project_keeps_values_whose_type_does_not_match():
    spec = {"a": {"b": True}, "c": [{"d": True}], "e": True}
    assert read_views.project({"a": None, "c": "x", "e": [1], "z": 1}, spec) == {"a": None, "c": "x", "e": [1]}
    assert read_views.project({"c": [{"d": 1, "q": 2}, 3]}, spec) == {"c": [{"d": 1}, 3]}
