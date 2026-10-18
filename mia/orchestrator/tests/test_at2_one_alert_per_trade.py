"""AT-2 (T-1005, approve-to-track): an idea the trader approved and bought is ONE trade with its position. The idea's
STOP_HIT (subject idea:<id>) and the Tracker's STOP_HIT (subject pos:<id>) used to be two alerts with two ids; the
service now re-keys an ENTERED-linked idea fact to its position, so the trade has one alert. SIMULATED rows only."""
from __future__ import annotations

from orchestrator.alerts.model import alert_id
from orchestrator.ideas.store import IdeaStore

AT = "2026-10-19T04:00:00+00:00"   # Monday 09:30 IST


def _store(tmp_path):
    s = IdeaStore(tmp_path / "orchestrator.sqlite3", "LIVE")
    s.initialize()
    return s


def _link(store, idea_id, position_id, state="ENTERED"):
    with store.connect() as conn:
        conn.execute("INSERT INTO idea_position_links (link_id, idea_id, inbox_event_id, category, segment, tradingsymbol, "
                     "session, state, position_id, approved_at, entered_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                     (f"lk-{idea_id}", idea_id, f"ev-{idea_id}", "OPTION_IDEA", "FNO", "XSIM26OCT100CE", "2026-10-19", state,
                      position_id, AT, AT if state == "ENTERED" else None, AT))


def _idea_stop(store, event_id, idea_id):
    store.inbox.accept(event_id=event_id, source="IDEAS", category="OPTION_IDEA", title="STOP_HIT (SIMULATED)",
                       message="SIMULATED", payload={"event_type": "STOP_HIT", "idea_id": idea_id,
                                                     "tradingsymbol": "XSIM26OCT100CE"},
                       symbol="XSIM", event_at=AT, status="ALERT_ONLY")


def _tracker_stop(store, event_id, position_id):
    payload = {"event_id": event_id, "event_type": "STOP_HIT", "position_id": position_id, "tradingsymbol": "XSIM26OCT100CE",
               "event_timestamp": "2026-10-19T04:00:05+00:00"}
    store.inbox.accept(event_id=event_id, source="TRACKER", category="PERSONAL_TRADE", title="STOP_HIT (SIMULATED)",
                       message="SIMULATED", payload=payload, symbol="XSIM", event_at=payload["event_timestamp"],
                       status="ALERT_ONLY")


def _alerts(store):
    with store.connect() as conn:
        return [dict(r) for r in conn.execute("SELECT alert_id, subject, reports FROM alerts")]


def test_the_ideas_stop_and_the_trackers_stop_for_one_entered_trade_are_one_alert(tmp_path):
    store = _store(tmp_path)
    _link(store, "I-1", "P-SIM-1")
    _idea_stop(store, "idea-ev-1", "I-1")
    _tracker_stop(store, "trk-ev-1", "P-SIM-1")
    rows = _alerts(store)
    assert len(rows) == 1, rows
    assert rows[0]["alert_id"] == alert_id("STOP_HIT", "pos:P-SIM-1", "2026-10-19") and rows[0]["reports"] == 2


def test_an_idea_that_was_not_bought_keeps_its_own_alert(tmp_path):
    store = _store(tmp_path)
    _link(store, "I-2", None, state="WAITING_ENTRY")    # approved, not bought
    _idea_stop(store, "idea-ev-2", "I-2")
    _tracker_stop(store, "trk-ev-2", "P-OTHER")
    subjects = sorted(r["subject"] for r in _alerts(store))
    assert subjects == ["idea:I-2", "pos:P-OTHER"]


def test_t1042_an_untracked_idea_stop_is_info_and_a_tracked_one_is_action():
    """AT-8 (T-1042): the alert service raises an unheld idea's STOP_HIT to ACTION only while the trader tracks the idea
    (a WAITING_ENTRY / ENTERED link); without one it stays INFO, like the idea's target hit."""
    import sqlite3
    from orchestrator import alert_budget
    from orchestrator.alerts import facts, service
    acfg = alert_budget.load_config()
    item = {"event_id": "e1", "status": "PENDING_APPROVAL", "category": "OPTION_IDEA", "source": "IDEAS",
            "event_at": "2026-10-16T11:00:00+05:30", "received_at": "2026-10-16T11:00:01+05:30", "symbol": "X",
            "payload": {"event_type": "STOP_HIT", "idea_id": "i1"}}
    fact = facts.from_inbox(item, acfg)
    assert fact.severity == "info"
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE idea_position_links (idea_id TEXT, state TEXT, position_id TEXT, entered_at TEXT)")
    assert service.tracked_idea(conn, fact).severity == "info"
    conn.execute("INSERT INTO idea_position_links VALUES ('i1', 'WAITING_ENTRY', NULL, NULL)")
    assert service.tracked_idea(conn, fact).severity == "action"
