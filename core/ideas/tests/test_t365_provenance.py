"""T-365 (P-001 / P-002 / K-003 / K-004): provenance stamps, the REPLAYED_INTO_LIVE quarantine and the live-pass
date guard. Expected values are written out independently (hashlib over literal file texts, literal dates)."""
from __future__ import annotations

import hashlib
import json
import sqlite3
from contextlib import contextmanager
from datetime import date, datetime, timezone

import pytest

from shared.observability import provenance
from ideas.ideas.lifecycle import Idea
from shared.session import IST
from ideas.ideas.store import IdeaStore
from ideas.ideas.store_schema import QUARANTINE_MIGRATION

TODAY = date(2026, 10, 5)
PAST = date(2026, 9, 22)
CONTRACT = {"tradingsymbol": "X26OCT105CE", "instrument_token": 9, "underlying": "X", "expiry": "2026-10-27",
            "strike": 105.0, "option_type": "CE", "lot_size": 100, "exchange": "NFO", "label": "X OCT 105 CE",
            "strike_display": "105", "expiry_display": "27 Oct 2026"}
LEVELS = dict(stop=4.2, targets=[6.0, 6.5, 7.2], reasons=["test"])


def at(day: date, hm: str) -> datetime:
    return datetime.combine(day, datetime.strptime(hm, "%H:%M").time(), IST)


def make(idea_id: str, day: date, steps, status="ACTIVE", family="OTHER") -> Idea:
    idea = Idea(idea_id=idea_id, kind="OPTION", symbol="X", side="BUY", family=family, horizon="OPTION", entry=5.1,
                entry_at=at(day, "10:00"), stop=4.2, targets=[6.0, 6.5, 7.2], reasons=["test"], opened_session=day,
                contract=dict(CONTRACT), status=status, notify=True)
    for kind, when, price, detail in steps:
        idea.emit(kind, when, price, **detail)
    return idea


@pytest.fixture(autouse=True)
def _fixed_stamp(monkeypatch):
    monkeypatch.setattr(provenance, "code_commit", lambda: "abc1234")


def live_store(tmp_path) -> IdeaStore:
    s = IdeaStore(tmp_path / "orchestrator.sqlite3", "LIVE")
    s.initialize()
    return s


# ── the effective-config id ─────────────────────────────────────────────────────────────────────────────────────
def test_config_id_covers_yaml_json_and_behaviour_env_but_never_secrets(tmp_path):
    cfg = tmp_path / "config"
    cfg.mkdir()
    (cfg / "risk.yaml").write_text("a: 1\n", encoding="utf-8")
    (cfg / "market_calendar.json").write_text("{}", encoding="utf-8")
    env = {"IDEAS_WORKER_ENABLED": "1", "KITE_ACCESS_TOKEN": "secret", "AIAD_CLIENT_TOKEN": "s",
           "ORCHESTRATOR_DB_PATH": "/x", "ORCHESTRATOR_UNDERLYING_BARS": "engine", "HOME": "/root"}
    expected = hashlib.sha256()
    for name, text in (("market_calendar.json", "{}"), ("risk.yaml", "a: 1\n")):
        expected.update(b"F\0" + name.encode() + b"\0" + text.encode() + b"\0")
    for name, value in (("IDEAS_WORKER_ENABLED", "1"), ("ORCHESTRATOR_UNDERLYING_BARS", "engine")):
        expected.update(b"E\0" + name.encode() + b"=" + value.encode() + b"\0")
    got = provenance.effective_config(cfg, env)
    assert got["config_id"] == expected.hexdigest()
    assert got["env_keys"] == ["IDEAS_WORKER_ENABLED", "ORCHESTRATOR_UNDERLYING_BARS"]
    first = got["config_id"]
    assert provenance.effective_config(cfg, {**env, "IDEAS_WORKER_ENABLED": "0"})["config_id"] != first
    (cfg / "market_calendar.json").write_text('{"holidays": []}', encoding="utf-8")
    assert provenance.effective_config(cfg, env)["config_id"] != first


def test_code_commit_falls_back_to_an_installer_version_file(tmp_path, monkeypatch):
    monkeypatch.undo()   # the real function, not the fixed stamp
    import shared.observability.version as version
    monkeypatch.setattr(version, "build_info", lambda service: {"commit": "unknown"})
    monkeypatch.setattr(provenance, "CORE_ROOT", tmp_path / "core")
    (tmp_path / "VERSION").write_text("deadbee\n", encoding="utf-8")
    assert provenance.code_commit() == "deadbee"
    (tmp_path / "VERSION").unlink()
    assert provenance.code_commit() == "unknown"


# ── stamps on new records ───────────────────────────────────────────────────────────────────────────────────────
def test_new_idea_events_carry_commit_config_and_source(tmp_path):
    s = live_store(tmp_path)
    s.save_ideas([make("A", TODAY, [("IDEA", at(TODAY, "10:06"), 5.1, dict(LEVELS))])],
                 detected_at=at(TODAY, "10:07"), live_session=TODAY)
    with sqlite3.connect(s.database_path) as conn:
        row = conn.execute("SELECT code_commit, config_id, data_source, provenance FROM idea_events").fetchone()
        registry = conn.execute("SELECT config_id FROM config_registry").fetchall()
    assert row[0] == "abc1234" and len(row[1]) == 64 and row[2] == "ZERODHA_HISTORICAL" and row[3] is None
    assert (row[1],) in registry
    event = s.idea("A")["events"][0]
    assert event["code_commit"] == "abc1234" and event["config_id"] == row[1]


def test_a_past_decision_reconstructs_to_its_code_and_config(tmp_path):
    cfg = tmp_path / "config"
    cfg.mkdir()
    (cfg / "risk.yaml").write_text("max_loss: 1000\n", encoding="utf-8")
    db = tmp_path / "o.db"

    @contextmanager
    def connect():
        conn = sqlite3.connect(db)
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    provenance.record(connect, cfg)
    decision = provenance.stamp(None, cfg)
    (cfg / "risk.yaml").write_text("max_loss: 5000\n", encoding="utf-8")   # config edited after the decision
    provenance.record(connect, cfg)
    assert provenance.stamp(None, cfg)["config_id"] != decision["config_id"]
    with connect() as conn:
        back = provenance.resolve(conn, decision["config_id"])
    assert back["verified"] is True and back["code_commit"] == "abc1234"
    assert back["files"]["risk.yaml"] == "max_loss: 1000\n"


def test_the_registry_row_records_the_callers_clock(tmp_path):
    """T-2145: provenance is shared plumbing now (shared.observability) and has no decisions clock of its own: the
    first_seen_at of a registry row is the ``now`` the caller passes (decisions passes its clock seam, so a sandbox day
    keeps simulated time), and the wall clock in UTC only when none is given."""
    cfg = tmp_path / "config"
    cfg.mkdir()
    (cfg / "risk.yaml").write_text("max_loss: 1000\n", encoding="utf-8")
    effective = provenance.effective_config(cfg, environ={})
    simulated = datetime(2026, 10, 5, 4, 0, tzinfo=timezone.utc)
    conn = sqlite3.connect(":memory:")
    provenance.record_in(conn, effective, now=simulated)
    assert conn.execute("SELECT first_seen_at FROM config_registry").fetchone()[0] == "2026-10-05T04:00:00+00:00"
    other = sqlite3.connect(":memory:")
    before = datetime.now(timezone.utc)
    provenance.record_in(other, effective)
    seen = datetime.fromisoformat(other.execute("SELECT first_seen_at FROM config_registry").fetchone()[0])
    assert seen.tzinfo is not None and seen >= before


def test_the_tracker_reads_no_decisions_code():
    """T-2145: trades stamps its records with the shared provenance module; T-2165 moved its last decisions import (the
    worker supervisor) to shared.observability; personal_trades imports no orchestrator package at all."""
    import re
    from pathlib import Path
    trades = Path(provenance.__file__).resolve().parents[2] / "trades"
    # owner 9 Nov 2026: the tracker is personal_trades.py and the modules it was split into (personal_*.py)
    text = "\n".join(p.read_text(encoding="utf-8") for p in sorted(trades.glob("personal_*.py")))
    assert not re.search(r"^\s*(from|import)\s+ideas\b", text, re.M)
    assert "from shared.observability.provenance import stamp" in text


def test_engine_signal_rows_get_the_stamp_on_receipt(tmp_path):
    from ideas import signal_router
    source = open(signal_router.__file__, encoding="utf-8").read()
    assert "code_commit, config_id, data_source)" in source   # insert names the stamp columns


def test_config_snapshot_writes_the_same_config_id(tmp_path):
    from ideas.config_snapshot import ConfigSnapshot
    cfg = tmp_path / "config"
    cfg.mkdir()
    (cfg / "risk.yaml").write_text("a: 1\n", encoding="utf-8")
    db = tmp_path / "o.db"

    @contextmanager
    def connect():
        conn = sqlite3.connect(db)
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    assert ConfigSnapshot(connect, None, cfg, throttle_seconds=0).check() == "BASELINE"
    with connect() as conn:
        stored = conn.execute("SELECT config_id, code_commit FROM config_snapshots").fetchone()
    assert stored == (provenance.effective_config(cfg)["config_id"], "abc1234")


def test_tracker_personal_events_carry_the_stamp():
    from trades import personal_trades
    assert personal_trades._provenance() == {"code_commit": "abc1234",
                                             "config_id": provenance.effective_config()["config_id"]}


# ── the live-pass date guard (cause of K-003) ───────────────────────────────────────────────────────────────────
def test_a_live_pass_never_creates_a_past_session_idea(tmp_path):
    s = live_store(tmp_path)
    created = s.save_ideas([make("OLD", PAST, [("IDEA", at(PAST, "10:06"), 5.1, dict(LEVELS))]),
                            make("NEW", TODAY, [("IDEA", at(TODAY, "10:06"), 5.1, dict(LEVELS))])],
                           detected_at=at(TODAY, "10:07"), live_session=TODAY)
    assert [c["payload"]["idea_id"] for c in created] == ["NEW"]
    assert s.idea("OLD") is None and s.last_save["past_session_skipped"] == 1


def test_a_past_dated_event_of_a_stored_idea_is_quarantined_not_alerted(tmp_path):
    s = live_store(tmp_path)
    first = [("IDEA", at(PAST, "10:06"), 5.1, dict(LEVELS))]
    s.save_ideas([make("M", PAST, first)], detected_at=at(PAST, "10:07"))   # observed live on its own day
    late = first + [("ACTIVATED", at(PAST, "11:00"), 5.1, dict(LEVELS))]
    created = s.save_ideas([make("M", PAST, late)], detected_at=at(TODAY, "09:30"), live_session=TODAY)
    # T-3110: never an entry; one quiet row says it is a replay, reported now
    assert [(c["status"], c["payload"]["event_type"], c["payload"]["detail"]["reason"]) for c in created] == [
        ("ALERT_ONLY", "NOT_OFFERED", "replayed")]
    types = {e["type"]: e.get("provenance") for e in s.idea("M")["events"]}
    assert types == {"IDEA": None, "ACTIVATED": "REPLAYED_INTO_LIVE"}


def test_replay_store_is_not_guarded(tmp_path):
    s = IdeaStore(tmp_path / "replay.sqlite3", "REPLAY")
    s.initialize()
    s.save_ideas([make("R", PAST, [("IDEA", at(PAST, "10:06"), 5.1, dict(LEVELS))])], live_session=TODAY)
    assert s.idea("R") is not None


# ── the one-time quarantine migration and the read filter ───────────────────────────────────────────────────────
def _seed_5_oct_burst(path):
    """The 5 Oct shape: idea events without detection time, received in the inbox days after their session."""
    s = IdeaStore(path, "LIVE")
    s.initialize()
    with sqlite3.connect(path) as conn:
        conn.execute("DELETE FROM provenance_migrations WHERE name=?", (QUARANTINE_MIGRATION,))   # a pre-T-365 database
        for idea_id, day in (("PASTIDEA", PAST), ("TODAYIDEA", TODAY)):
            conn.execute("INSERT INTO ideas VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                         (idea_id, "LIVE", "OPTION", "X", "BUY", "OTHER", "OPTION", "ACTIVE", day.isoformat(),
                          at(day, "10:06").isoformat(), at(TODAY, "15:26").isoformat(),
                          json.dumps({"idea_id": idea_id, "status": "ACTIVE", "kind": "OPTION", "symbol": "X",
                                      "opened_session": day.isoformat(), "entry_at": at(day, "10:06").isoformat()})))
            conn.execute("INSERT INTO idea_events (event_id, idea_id, mode, type, at, price, detail_json, message)"
                         " VALUES (?,?,?,?,?,?,?,?)", (f"{idea_id}-e", idea_id, "LIVE", "IDEA",
                                                       at(day, "10:06").isoformat(), 5.1, "{}", "m"))
            conn.execute("INSERT INTO notification_inbox (event_id, received_at, event_at, source, category, symbol,"
                         " test, title, message, payload_json, status, segment) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                         (f"{idea_id}-e", datetime(2026, 10, 5, 4, 30, tzinfo=timezone.utc).isoformat(),
                          at(day, "10:06").isoformat(), "IDEAS", "OPTION_IDEA", "X", 0, "t", "m",
                          json.dumps({"idea_id": idea_id}), "PENDING_APPROVAL", "FNO"))


def test_quarantine_migration_marks_replayed_rows_and_is_idempotent(tmp_path):
    path = tmp_path / "orchestrator.sqlite3"
    _seed_5_oct_burst(path)
    s = IdeaStore(path, "LIVE")
    s.initialize()
    s.initialize()   # second start: nothing more happens
    with sqlite3.connect(path) as conn:
        events = dict(conn.execute("SELECT event_id, provenance FROM idea_events"))
        inbox = {r[0]: (r[1], r[2]) for r in conn.execute("SELECT event_id, provenance, status FROM notification_inbox")}
        quarantined = [r[0] for r in conn.execute("SELECT idea_id FROM idea_quarantine")]
        rows = conn.execute("SELECT rows FROM provenance_migrations WHERE name=?", (QUARANTINE_MIGRATION,)).fetchone()
    assert events == {"PASTIDEA-e": "REPLAYED_INTO_LIVE", "TODAYIDEA-e": None}
    assert inbox["PASTIDEA-e"] == ("REPLAYED_INTO_LIVE", "LAPSED") and inbox["TODAYIDEA-e"] == (None, "PENDING_APPROVAL")
    assert quarantined == ["PASTIDEA"] and rows == (1,)
    assert len(events) == 2   # nothing deleted


def test_quarantined_rows_are_hidden_by_default_and_shown_on_request(tmp_path):
    path = tmp_path / "orchestrator.sqlite3"
    _seed_5_oct_burst(path)
    s = IdeaStore(path, "LIVE")
    s.initialize()
    assert [i["idea_id"] for i in s.ideas()] == ["TODAYIDEA"]
    assert {i["idea_id"] for i in s.ideas(include_quarantined=True)} == {"PASTIDEA", "TODAYIDEA"}
    assert s.ideas(session=PAST.isoformat()) == []          # session outcomes / ideas-of-a-day read path
    assert [i["event_id"] for i in s.inbox.items()] == ["TODAYIDEA-e"]
    assert {i["event_id"] for i in s.inbox.items(include_quarantined=True)} == {"PASTIDEA-e", "TODAYIDEA-e"}
    assert s.inbox.counts() == {"PENDING_APPROVAL": 1}
    assert s.inbox.counts(include_quarantined=True) == {"PENDING_APPROVAL": 1, "LAPSED": 1}
    from ideas import session_outcomes
    assert "PASTIDEA" not in json.dumps(session_outcomes.build(s, PAST), default=str)


def test_api_query_parameter_shows_quarantined(tmp_path):
    from ideas.ideas.router import idea_lists, inbox_reads
    source = "".join(open(m.__file__, encoding="utf-8").read() for m in (idea_lists, inbox_reads))
    assert source.count("include_quarantined: bool = False") >= 2
