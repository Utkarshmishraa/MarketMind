"""T-229 Batch 1: personal events are ALERT_ONLY, pending items lapse with a reason, and the one-off migrations
(personal -> ALERT_ONLY, D4 backlog lapse, RC5 premature-expiry void) are idempotent on a copy of an old database."""
from __future__ import annotations

import hashlib
import json
import shutil
import sqlite3
from dataclasses import replace
from datetime import date, datetime, time, timedelta

import pytest
from fastapi.testclient import TestClient

from orchestrator.api import create_app
from orchestrator.ideas import monitor
from orchestrator.ideas.series import IST
from orchestrator.ideas.store import PREMATURE_EXPIRY, IdeaStore
from orchestrator.tests.test_runtime import make_settings

DAY = date(2026, 10, 5)


def ist(day: date, hm: str) -> datetime:
    return datetime.combine(day, time.fromisoformat(hm), IST)


@pytest.fixture
def pinned(monkeypatch):
    def pin(stamp: datetime):
        monkeypatch.setattr(monitor, "clock", lambda: stamp)
    pin(ist(DAY, "12:40"))
    return pin


CFG = monitor.load_monitoring()


def item(category="OPTION_IDEA", event_type="IDEA", at=None, idea_id="i1", status="PENDING_APPROVAL", contract=None):
    return {"event_id": f"{idea_id}:{event_type}", "category": category, "status": status,
            "event_at": (at or ist(DAY, "10:00")).isoformat(),
            "payload": {"idea_id": idea_id, "event_type": event_type, "contract": contract}}


def idea(status="PENDING", events=()):
    return {"idea_id": "i1", "status": status, "events": [{"type": t, "at": a.isoformat()} for t, a in events]}


# ── lapse rules (§2.6, D1 defaults) ──

def test_untriggered_option_idea_lapses_at_the_idea_cutoff():
    row = item()
    assert monitor.lapse_reason(row, idea(), ist(DAY, "14:59"), CFG) is None
    assert monitor.lapse_reason(row, idea(), ist(DAY, "15:00"), CFG).startswith("idea expired")


def test_activation_is_actionable_for_30_minutes():
    row = item(event_type="ACTIVATED", at=ist(DAY, "12:31"))
    active = idea("ACTIVE", [("ACTIVATED", ist(DAY, "12:31"))])
    assert monitor.lapse_reason(row, active, ist(DAY, "13:00"), CFG) is None
    assert monitor.lapse_reason(row, active, ist(DAY, "13:01"), CFG) == "age (30 min after activated)"
    # the IDEA row of an idea that activated lapses with it
    assert monitor.lapse_reason(item(), active, ist(DAY, "13:01"), CFG) == "age (30 min after activation)"


def test_idea_leaving_an_actionable_status_lapses_its_entry_rows():
    stopped = idea("CLOSED", [("ACTIVATED", ist(DAY, "10:00")), ("STOP_HIT", ist(DAY, "10:10"))])
    assert monitor.lapse_reason(item(), stopped, ist(DAY, "10:11"), CFG) == "idea invalidated (STOP_HIT)"
    assert monitor.lapse_reason(item(), idea("EXPIRED"), ist(DAY, "10:11"), CFG) == "idea expired"
    # a lifecycle notice (not an entry) is not lapsed by its own exit; it lapses at the session close
    notice = item(event_type="TARGET_1_HIT")
    assert monitor.lapse_reason(notice, stopped, ist(DAY, "10:11"), CFG) is None
    assert monitor.lapse_reason(notice, stopped, ist(DAY, "15:40"), CFG) == "end of session"   # T-873: FO.close


def test_watchlist_index_plan_stock_and_contract_rules():
    assert monitor.lapse_reason(item("WATCHLIST", "WATCHLIST"), idea("WATCH"), ist(DAY, "15:39"), CFG) is None
    assert monitor.lapse_reason(item("WATCHLIST", "WATCHLIST"), idea("WATCH"), ist(DAY, "15:40"), CFG) == "end of session"
    plan = item("INDEX_PLAN", None, at=ist(DAY, "09:30"))
    assert monitor.lapse_reason(plan, None, ist(DAY + timedelta(days=1), "09:00"), CFG) == "end of session"
    # a stock idea from Friday's after-close scan stays actionable through Monday's session (1 session)
    friday = item("STOCK_IDEA", "NEW_IDEA", at=ist(date(2026, 10, 9), "16:00"))
    assert monitor.lapse_reason(friday, None, ist(date(2026, 10, 12), "15:00"), CFG) is None
    assert monitor.lapse_reason(friday, None, ist(date(2026, 10, 12), "15:40"), CFG).startswith("end of session")   # T-873
    expired = {"state": "EXPIRED", "reason": "contract expired on 2026-09-30"}
    assert monitor.lapse_reason(item(), idea(), ist(DAY, "10:01"), CFG, expired).startswith("contract EXPIRED")
    # other categories (Orchestrator TRADE events, personal alerts) never lapse
    assert monitor.lapse_reason(item("TRADE", "TARGET_1_HIT"), None, ist(DAY + timedelta(days=3), "10:00"), CFG) is None


def test_invalid_config_fails_closed():
    with pytest.raises(monitor.MonitoringConfigError):
        monitor.load_monitoring({"staged": {"idea_expiry": "15:00"}})
    broken = {"staged": {"idea_expiry": "15:00"}, "monitoring": {"approval_lapse": {}}}
    with pytest.raises(monitor.MonitoringConfigError):
        monitor.load_monitoring(broken)


# ── ALERT_ONLY, sweep, queue, approval guard (live app) ──

def accept(store, event_id, at, category="OPTION_IDEA", event_type="IDEA", idea_id=None):
    return store.inbox.accept(event_id=event_id, source="IDEAS", category=category, title=f"{event_type} · X",
                              message="SIMULATED test item", symbol="X", event_at=at.isoformat(),
                              payload={"idea_id": idea_id, "event_type": event_type, "kind": "OPTION"})


def test_personal_events_are_alert_only_and_never_pending(tmp_path, pinned):
    settings = make_settings(tmp_path / "o.sqlite3", insight=False)
    event = {"event_id": "p1", "category": "PERSONAL_TRADE", "source": "PERSONAL", "event_type": "STOP_NEAR",
             "tradingsymbol": "X26OCT100CE", "underlying": "X", "message": "Near the stop.",
             "avg_price": 10.0, "contract": {"tradingsymbol": "X26OCT100CE", "label": "X OCT 100 CE"},
             "event_timestamp": ist(DAY, "11:00").isoformat()}
    with TestClient(create_app(settings)) as client:
        accepted = client.post("/api/orchestrator/inbox/personal-events", json=event).json()
        assert accepted["inbox_status"] == "ALERT_ONLY"
        listed = client.get("/api/orchestrator/inbox").json()
        assert listed["pending_by_segment"] == {"STOCK": 0, "FNO": 0}
        row = listed["items"][0]
        assert row["payload"]["avg_price"] == 10.0 and row["payload"]["contract"]["label"] == "X OCT 100 CE"  # T-218
        assert "forward_status" not in row and row["decision_note"].startswith("T-229")
        assert client.get("/api/orchestrator/inbox", params={"view": "queue"}).json()["items"] == []
        refused = client.post("/api/orchestrator/inbox/p1/approve", json={})
        assert refused.status_code == 409 and "ALERT_ONLY" in refused.json()["detail"]


def test_queue_is_oldest_first_and_lapsed_items_cannot_be_approved(tmp_path, pinned):
    settings = make_settings(tmp_path / "o.sqlite3", insight=False)
    store = IdeaStore(settings.database_path, "LIVE")
    store.initialize()
    accept(store, "late", ist(DAY, "12:00"))
    accept(store, "early", ist(DAY, "10:00"))
    accept(store, "activated", ist(DAY, "11:00"), event_type="ACTIVATED")   # lapses at 11:30
    with TestClient(create_app(settings)) as client:
        queue = client.get("/api/orchestrator/inbox", params={"view": "queue"}).json()["items"]
        assert [i["event_id"] for i in queue] == ["early", "late"]
        # T-442: the read leaves the expired item out of the queue and writes nothing; the background sweep stores it
        assert store.inbox.get("activated")["status"] == "PENDING_APPROVAL"
        assert monitor.sweep(store) == [("activated", "age (30 min after activated)")]
        lapsed = store.inbox.get("activated")
        assert lapsed["status"] == "LAPSED" and lapsed["decision_note"] == "lapsed: age (30 min after activated)"
        assert lapsed["history"][-1]["from"] == "PENDING_APPROVAL" and lapsed["history"][-1]["to"] == "LAPSED"
        pinned(ist(DAY, "15:00"))
        refused = client.post("/api/orchestrator/inbox/early/approve", json={})
        assert refused.status_code == 409 and refused.json()["detail"].startswith("Lapsed: idea expired")
        assert store.inbox.get("early")["status"] == "LAPSED"
    # reversible: restore puts it back (history kept); the next sweep applies the rules again
    assert store.inbox.restore("early") and store.inbox.get("early")["status"] == "PENDING_APPROVAL"
    assert [h["to"] for h in store.inbox.get("early")["history"]] == ["LAPSED", "PENDING_APPROVAL"]
    assert monitor.sweep(store, ist(DAY, "15:01")) == [("early", "idea expired (entry did not trade by 15:00 IST)"),
                                                       ("late", "idea expired (entry did not trade by 15:00 IST)")]
    assert monitor.sweep(store, ist(DAY, "15:02")) == []   # idempotent


def test_replay_rows_never_lapse(tmp_path):
    store = IdeaStore(tmp_path / "r.sqlite3", "REPLAY")
    store.initialize()
    accept(store, "old", ist(date(2026, 9, 30), "10:00"))
    assert monitor.sweep(store, ist(DAY, "15:00")) == []
    assert store.inbox.get("old")["status"] == "PENDING_APPROVAL"


# ── migrations on a copy of an old-schema database ──

OLD_SCHEMA = """
CREATE TABLE notification_inbox (event_id TEXT PRIMARY KEY, received_at TEXT NOT NULL, event_at TEXT,
    source TEXT NOT NULL, category TEXT NOT NULL, symbol TEXT, test INTEGER NOT NULL, title TEXT NOT NULL,
    message TEXT NOT NULL, payload_json TEXT NOT NULL, status TEXT NOT NULL, decided_at TEXT, decision_note TEXT,
    forwarded_at TEXT, forward_status TEXT, segment TEXT);
CREATE TABLE ideas (idea_id TEXT PRIMARY KEY, mode TEXT NOT NULL, kind TEXT, symbol TEXT, side TEXT, family TEXT,
    horizon TEXT, status TEXT, opened_session TEXT, entry_at TEXT, updated_at TEXT, payload_json TEXT NOT NULL);
CREATE TABLE idea_events (event_id TEXT PRIMARY KEY, idea_id TEXT NOT NULL, mode TEXT NOT NULL, type TEXT NOT NULL,
    at TEXT NOT NULL, price REAL, detail_json TEXT NOT NULL, message TEXT NOT NULL);
"""
IDFC = "75f1d5271b87acb1"


def old_database(path):
    """The live database as it was on 5 Oct before T-229 (shape only; SIMULATED rows)."""
    conn = sqlite3.connect(path)
    conn.executescript(OLD_SCHEMA)

    def inbox(event_id, at, category, status, payload, segment="FNO"):
        conn.execute("INSERT INTO notification_inbox VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                     (event_id, at, at, "IDEAS", category, "X", 0, "t", "SIMULATED", json.dumps(payload), status,
                      None, None, None, None, segment))
    contract = {"tradingsymbol": "IDFCFIRSTB26OCT82CE", "instrument_token": 20866306, "expiry": "2026-10-27"}
    conn.execute("INSERT INTO ideas VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                 (IDFC, "LIVE", "OPTION", "IDFCFIRSTB", "BUY", "STAGED_BREAKOUT", "OPTION", "ACTIVE", "2026-10-05",
                  ist(DAY, "12:31").isoformat(), ist(DAY, "12:35").isoformat(),
                  json.dumps({"idea_id": IDFC, "status": "ACTIVE", "kind": "OPTION", "symbol": "IDFCFIRSTB",
                              "contract": contract})))
    for event_id, kind, hm in (("w", "WATCHLIST", "10:55"), ("i", "IDEA", "11:24"), ("x", "IDEA_EXPIRED", "15:00"),
                               ("a", "ACTIVATED", "12:31")):   # inserted in pass order: the expiry before activation
        conn.execute("INSERT INTO idea_events VALUES (?,?,?,?,?,?,?,?)",
                     (f"{IDFC}-{event_id}", IDFC, "LIVE", kind, ist(DAY, hm).isoformat(), 1.2, "{}", kind))
        if kind != "WATCHLIST":
            inbox(f"{IDFC}-{event_id}", ist(DAY, hm).isoformat(), "OPTION_IDEA", "PENDING_APPROVAL",
                  {"idea_id": IDFC, "event_type": kind, "contract": contract})
    inbox("personal-1", ist(DAY, "11:00").isoformat(), "PERSONAL_TRADE", "PENDING_APPROVAL",
          {"event_type": "PERSONAL_OPENED", "position_id": "pos1"})
    inbox("old-option", ist(date(2026, 10, 1), "10:00").isoformat(), "OPTION_IDEA", "PENDING_APPROVAL",
          {"idea_id": "gone", "event_type": "IDEA"})
    inbox("old-stock", ist(date(2026, 10, 1), "10:00").isoformat(), "STOCK_IDEA", "PENDING_APPROVAL",
          {"idea_id": "s-old", "event_type": "NEW_IDEA"}, "STOCK")
    inbox("friday-stock", ist(date(2026, 10, 2), "16:00").isoformat(), "STOCK_IDEA", "PENDING_APPROVAL",
          {"idea_id": "s-new", "event_type": "NEW_IDEA"}, "STOCK")
    inbox("old-trade", ist(date(2026, 10, 1), "10:00").isoformat(), "TRADE", "PENDING_APPROVAL", {"event_type": "X"})
    inbox("approved", ist(date(2026, 10, 1), "10:00").isoformat(), "OPTION_IDEA", "APPROVED", {"event_type": "IDEA"})
    conn.commit()
    conn.close()


def dump(path) -> dict:
    conn = sqlite3.connect(path)
    out = {table: sorted(map(tuple, conn.execute(f"SELECT * FROM {table}").fetchall()), key=repr)
           for table in ("notification_inbox", "idea_events", "idea_position_links", "inbox_migrations")}
    conn.close()
    return out


def test_migrations_on_a_copy_of_an_old_database(tmp_path, pinned):
    original = tmp_path / "orchestrator.sqlite3"
    old_database(original)
    before = hashlib.sha256(original.read_bytes()).hexdigest()
    copy = tmp_path / "copy.sqlite3"
    shutil.copy(original, copy)
    store = IdeaStore(copy, "LIVE")
    store.initialize()
    assert hashlib.sha256(original.read_bytes()).hexdigest() == before   # the original is never touched

    status = {i["event_id"]: i for i in store.inbox.items(limit=100)}
    # 1. personal pending -> ALERT_ONLY
    assert status["personal-1"]["status"] == "ALERT_ONLY"
    assert status["personal-1"]["decision_note"] == "T-229: personal event, not approvable"
    # 2. D4: the pre-today backlog lapses by the sweep's rule; a stock idea still in its session window stays
    assert status["old-option"]["status"] == "LAPSED"
    assert status["old-option"]["decision_note"].startswith("lapsed: T-229 migration: idea expired")
    assert status["old-stock"]["status"] == "LAPSED"
    assert status["friday-stock"]["status"] == "PENDING_APPROVAL"   # Fri (holiday) after close -> Mon close
    assert status["old-trade"]["status"] == "PENDING_APPROVAL" and status["approved"]["status"] == "APPROVED"
    # 3. RC5: the premature IDEA_EXPIRED is voided (kept), its inbox row lapses with the reason
    assert status[f"{IDFC}-x"]["status"] == "LAPSED"
    assert status[f"{IDFC}-x"]["decision_note"] == f"lapsed: {PREMATURE_EXPIRY}"
    assert status[f"{IDFC}-i"]["status"] == status[f"{IDFC}-a"]["status"] == "PENDING_APPROVAL"   # today's: the sweep
    assert [e["type"] for e in store.ideas()[0]["events"]] == ["WATCHLIST", "IDEA", "ACTIVATED"]
    audit = store.ideas(include_void=True)[0]["events"]
    assert [(e["type"], e.get("void_reason")) for e in audit] == [
        ("WATCHLIST", None), ("IDEA", None), ("ACTIVATED", None), ("IDEA_EXPIRED", PREMATURE_EXPIRY)]
    assert store.inbox.migrations() == {"t229_personal_alert_only": 1, "t229_backlog_lapse": 2,
                                        "t229_void_premature_expiry": 1}
    assert store.links() == []
    # idempotent: a second start changes nothing
    first = dump(copy)
    store.initialize()
    IdeaStore(copy, "LIVE").initialize()
    assert dump(copy) == first


def test_monitoring_timings_do_not_change_the_idea_or_gate_config_version(tmp_path):
    """Tuning monitoring: changes no idea, cell or verdict, so neither version hash (nor the T-225 cache) moves."""
    from orchestrator.ideas.params import DEFAULT_PATH, load_params, versioned_bytes
    raw = DEFAULT_PATH.read_bytes()
    tuned = tmp_path / "ideas.yaml"
    tuned.write_bytes(raw.replace(b"after_activation_minutes: 30", b"after_activation_minutes: 45"))
    assert load_params(tuned)["config_version"] == load_params()["config_version"]
    assert load_params(tuned)["monitoring"]["approval_lapse"]["after_activation_minutes"] == 45
    assert b"monitoring:" not in versioned_bytes(raw) and b"staged:" in versioned_bytes(raw)
    changed = tmp_path / "staged.yaml"
    changed.write_bytes(raw.replace(b'idea_expiry: "CM_CAS.close-15m"', b'idea_expiry: "CM_CAS.close-10m"'))
    assert load_params(changed)["config_version"] != load_params()["config_version"]
