"""T-911: the one alert service (ideas/alerts/). Every test here fails on the code before T-911 (there was no
alerts table, no alert id, no cooldown, no expiry, acks were per event id and three producers had three id schemes).
Every position, idea and price is SIMULATED; no Kite, no network, no orders."""
from __future__ import annotations

import json
import re
import shutil
import sqlite3
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
import yaml

from ideas.alert_acks import AlertAcks, CriticalSnoozeRefused
from ideas.alerts import config as service_config
from ideas.alerts import facts, feed, service
from ideas.alerts.model import Fact, alert_id, alert_key
from ideas.ideas.store import IdeaStore
from ideas.storage import Repository

CORE = Path(__file__).resolve().parents[2]
UTC = timezone.utc
T0 = datetime(2026, 10, 19, 4, 0, tzinfo=UTC)   # 09:30 IST, Monday 19 Oct 2026
CFG = service_config.parse({"service": {
    "ttl_seconds": {"critical": 259200, "action": 600, "info": 300},
    "ttl_by_kind": {"STOP_NEAR": 600},
    "cooldown_seconds": {"default": 300, "by_kind": {"STOP_NEAR": 900}},
    "supersedes": {"STOP_HIT": ["STOP_NEAR"]},
    "derived": {"approach": {"stop_fraction": 0.25, "target_fraction": 0.15, "min_denominator_pct": 0.03}}}})


def _fact(kind="STOP_NEAR", subject="pos:P-SIM-1", severity="action", ref="r1", at=T0, as_of=None, **kw) -> Fact:
    return Fact(kind=kind, subject=subject, severity=severity, producer="TEST", producer_ref=ref, at=at,
                data_as_of=as_of, data_source="quote" if as_of else None, **kw)


@pytest.fixture
def store(tmp_path):
    s = IdeaStore(tmp_path / "orchestrator.sqlite3", "LIVE")
    s.initialize()
    return s


def _personal(event_id, event_type, position_id="P-SIM-1", quote_at="2026-10-19T03:59:57+00:00"):
    return {"event_id": event_id, "category": "PERSONAL_TRADE", "source": "PERSONAL", "event_type": event_type,
            "position_id": position_id, "tradingsymbol": "XSIM26OCT100CE", "event_timestamp": "2026-10-19T04:00:00+00:00",
            "quote_at": quote_at, "quote_basis": "kite_tick", "message": "SIMULATED"}


def _accept_personal(store, event):
    return store.inbox.accept(event_id=event["event_id"], source="TRACKER", category="PERSONAL_TRADE",
                              title=f"{event['event_type']} (SIMULATED)", message="SIMULATED", payload=event,
                              symbol="XSIM", event_at=event["event_timestamp"], status="ALERT_ONLY")


def _alerts(store, conn=None) -> list[dict]:
    if conn is not None:   # inside an open transaction: read through it
        return [dict(r) for r in conn.execute("SELECT * FROM alerts ORDER BY fired_at")]
    with store.connect() as own:
        return [dict(r) for r in own.execute("SELECT * FROM alerts ORDER BY fired_at")]


# â”€â”€ migrations â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

def test_alert_tables_are_numbered_migrations_of_the_orchestrator_list(store):
    from ideas.ideas.persistence_migrations import _MIGRATIONS
    assert [m.version for m in _MIGRATIONS] == [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16]   # T-3741: 16 book tape; T-3651: 15 alert fact log; T-3611: 14 alert news context; T-3554: 13 lifecycle episodes; T-3549: 12 alert lifecycle; T-3503: 11 alert event client ref; T-1338: 4 = links AUTO_ALERT basis; T-1579: 5 = card verdicts; T-1038: 6 close kind; T-2591: 7 trade assessment record; T-2040: 8 near misses; T-3111: 9 quiet log; T-3266: 10 options lane log
    assert "T-911" in _MIGRATIONS[1].name and _MIGRATIONS[2].apply is not None
    with store.connect() as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 16
        names = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        assert {"alerts", "alert_events", "alert_refs"} <= names
        conn.execute("INSERT INTO alert_events (alert_id, at, action) VALUES ('x', 'now', 'FIRED')")
        with pytest.raises(sqlite3.DatabaseError, match="append-only"):
            conn.execute("UPDATE alert_events SET action='X'")


def test_backfill_reports_recent_inbox_rows_and_keeps_old_acks(tmp_path):
    """An inbox written before T-911 (version 1, an ACK under the old per-event key): the upgrade gives the row an alert
    that is already acknowledged, so nothing re-escalates."""
    from shared.observability.sqlite_migrations import migrate
    from ideas.ideas.persistence_migrations import _MIGRATIONS
    from ideas.inbox import Inbox
    path = tmp_path / "old.sqlite3"
    inbox = Inbox(path)
    import ideas.ideas.persistence_migrations as pm
    real = pm.ensure_persistence_schema
    try:
        pm.ensure_persistence_schema = lambda p: migrate(p, _MIGRATIONS[:1])   # the pre-T-911 schema
        inbox.initialize()
    finally:
        pm.ensure_persistence_schema = real
    now = datetime.now(UTC)
    with sqlite3.connect(path) as conn:
        payload = _personal("old-1", "STOP_HIT")
        conn.execute("INSERT INTO notification_inbox (event_id, received_at, event_at, source, category, symbol, test,"
                     " title, message, payload_json, status) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                     ("old-1", now.isoformat(), now.isoformat(), "TRACKER", "PERSONAL_TRADE", "XSIM", 0, "t", "m",
                      json.dumps(payload), "ALERT_ONLY"))
        conn.execute("INSERT INTO alert_acks (alert_key, action, acked_at) VALUES ('old-1', 'ACK', ?)",
                     ((now + timedelta(seconds=5)).isoformat(),))
    assert migrate(path, _MIGRATIONS).applied == [2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16]   # T-3741: 16 book tape; T-3651: 15 alert fact log; T-3611: 14 alert news context; T-3554: 13; T-3549: 12; T-3503: 11; T-1579: 5 = card verdicts; T-1038: 6 = close kind; T-2591: 7; T-2040: 8; T-3111: 9; T-3266: 10
    with sqlite3.connect(path) as conn:
        conn.row_factory = sqlite3.Row
        row = dict(conn.execute("SELECT * FROM alerts").fetchone())
    assert row["kind"] == "STOP_HIT" and row["severity"] == "critical" and row["state"] == "ACKED"
    assert AlertAcks(Repository(path)).current(keys=[row["alert_id"]])["acks"][0]["acked"] is True


# â”€â”€ (1) the only creator; (2) stable id: two producers, one fact, one alert â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

def test_two_producers_reporting_the_same_fact_create_one_alert(store):
    """The Tracker's personal STOP_HIT and the Tracker setups pipeline's STOP_HIT on the same position, same session:
    one alert (reports 2), both evidence rows point at it, and the monitor feed lists it once."""
    _accept_personal(store, _personal("trk-a-1", "STOP_HIT"))
    other = {"event_id": "trk-b-1", "event_type": "STOP_HIT", "position_id": "P-SIM-1", "trade_id": "T-SIM",
             "event_timestamp": "2026-10-19T04:00:02+00:00", "observed_at": "2026-10-19T04:00:01+00:00"}
    store.inbox.accept(event_id="trk-b-1", source="TRACKER", category="TRADE", title="STOP_HIT (SIMULATED)",
                       message="SIMULATED", payload=other, symbol="XSIM", event_at=other["event_timestamp"])
    rows = _alerts(store)
    assert len(rows) == 1, rows
    alert = rows[0]
    assert alert["alert_id"] == alert_id("STOP_HIT", "pos:P-SIM-1", "2026-10-19") and alert["reports"] == 2
    assert alert["severity"] == "critical" and alert["state"] == "FIRING"
    with store.connect() as conn:
        refs = dict(conn.execute("SELECT producer_ref, alert_id FROM alert_refs").fetchall())
        shown = feed.annotate(conn, [{"event_id": "trk-b-1", "event_at": other["event_timestamp"]},
                                     {"event_id": "trk-a-1", "event_at": "2026-10-19T04:00:00+00:00"}],
                              datetime.now(UTC))
    assert refs == {"trk-a-1": alert["alert_id"], "trk-b-1": alert["alert_id"]}
    assert [a["alert_id"] for a in shown] == [alert["alert_id"]] and shown[0]["reports"] == 2


def test_the_same_report_again_is_a_duplicate_with_the_same_id(store):
    with store.connect() as conn:
        first = service.report_in(conn, _fact(ref="dup"), T0, cfg=CFG)
        again = service.report_in(conn, _fact(ref="dup"), T0 + timedelta(seconds=5), cfg=CFG)
    assert first["decision"] == "FIRED" and again["decision"] == "DUPLICATE" and again["alert_id"] == first["alert_id"]
    assert _alerts(store)[0]["reports"] == 1


def test_a_repeat_while_open_updates_the_alert_never_a_second_one(store):
    with store.connect() as conn:
        service.report_in(conn, _fact(ref="a"), T0, cfg=CFG)
        out = service.report_in(conn, _fact(ref="b"), T0 + timedelta(seconds=60), cfg=CFG)
    assert out["decision"] == "REFRESHED"
    (row,) = _alerts(store)
    # T-2006: the firing keeps its first evidence ref (its event_id in every reader); the repeat's ref "b" is in alert_refs
    assert row["reports"] == 2 and row["fire_no"] == 1 and row["producer_ref"] == "a"
    with store.connect() as conn:
        assert service.resolve_keys(conn, ["b"]) == {"b": row["alert_id"]}


# â”€â”€ (3) freshness and expiry â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

def test_data_age_at_fire_time_is_stored_and_the_alert_expires_after_its_ttl(store):
    with store.connect() as conn:
        service.report_in(conn, _fact(ref="f", as_of=T0 - timedelta(seconds=7)), T0, cfg=CFG)
        (row,) = _alerts(store, conn)
        assert row["data_age_s"] == 7.0 and row["data_source"] == "quote"
        assert row["expires_at"] == (T0 + timedelta(seconds=600)).isoformat()     # STOP_NEAR ttl_by_kind
        assert [a["alert_id"] for a in service.read(conn, now=T0 + timedelta(seconds=599))] == [row["alert_id"]]
        assert service.read(conn, now=T0 + timedelta(seconds=600)) == []          # expired: never open forever
        assert service.expire_due(conn, T0 + timedelta(seconds=601)) == 1
        history = service.read(conn, open_only=False, day="2026-10-19", now=T0 + timedelta(seconds=601))
    assert history[0]["state"] == "EXPIRED" and history[0]["data_age_s"] == 7.0


def test_unknown_data_time_is_never_shown_as_fresh(store):
    with store.connect() as conn:
        service.report_in(conn, _fact(ref="u"), T0, cfg=CFG)
        (view,) = service.read(conn, now=T0)
    assert view["data_age_s"] is None and view["data_time_known"] is False


def test_every_tier_has_a_finite_ttl_in_the_committed_config():
    cfg = service_config.load()
    assert cfg["error"] is None, cfg["error"]
    assert isinstance(cfg["ttl"]["critical"], float) and cfg["ttl"]["critical"] > 0
    assert all(v == "session_end" or v > 0 for v in [*cfg["ttl"].values(), *cfg["ttl_by_kind"].values()])


# â”€â”€ (4) cooldown, escalation â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

def test_a_repeat_inside_the_cooldown_is_suppressed_and_fires_again_after_it(store):
    ended = T0 + timedelta(seconds=600)               # TTL end
    with store.connect() as conn:
        service.report_in(conn, _fact(ref="c1"), T0, cfg=CFG)
        quiet = service.report_in(conn, _fact(ref="c2"), ended + timedelta(seconds=899), cfg=CFG)
        loud = service.report_in(conn, _fact(ref="c3"), ended + timedelta(seconds=901), cfg=CFG)
        events = [r[0] for r in conn.execute("SELECT action FROM alert_events ORDER BY id")]
    # T-3872: the end in IST as a clock reads it (was 'cooldown until 2026-10-19T04:25:00+00:00'); T0 is 09:30 IST
    assert quiet["decision"] == "SUPPRESSED" and quiet["reason"] == "cooldown until 09:55 IST"
    from ideas.alerts.model import cooldown_end_words
    assert cooldown_end_words(T0 + timedelta(hours=20), T0) == "05:30 IST on 20 Oct"   # another day is named
    assert loud["decision"] == "REFIRED" and loud["alert_key"] == f"{loud['alert_id']}#2"
    assert events == ["FIRED", "SUPPRESSED", "REFIRED"]    # the suppressed repeat is recorded, never shown


def test_severity_escalation_breaks_the_cooldown_and_an_acknowledgement(store):
    with store.connect() as conn:
        service.report_in(conn, _fact(kind="WATCH_LOST", subject="account:personal", ref="w1"), T0, cfg=CFG)
        service.record_ack(conn, "w1", "ACK", now=T0 + timedelta(seconds=10))
        assert _alerts(store, conn)[0]["state"] == "ACKED"
        same = service.report_in(conn, _fact(kind="WATCH_LOST", subject="account:personal", ref="w2"),
                                 T0 + timedelta(seconds=20), cfg=CFG)
        up = service.report_in(conn, _fact(kind="WATCH_LOST", subject="account:personal", severity="critical",
                                           ref="w3"), T0 + timedelta(seconds=30), cfg=CFG)
    assert same["decision"] == "REFRESHED" and up["decision"] == "ESCALATED"
    (row,) = _alerts(store)
    assert row["state"] == "FIRING" and row["severity"] == "critical" and row["acked_at"] is None and row["fire_no"] == 2


def test_t3503_a_retried_ack_with_its_client_ref_is_one_event_and_one_ack_row(store):
    """Review 13 Nov 2026: a retried ack (the same click sent twice) wrote two ACKED events and two ack rows."""
    with store.connect() as conn:
        service.report_in(conn, _fact(kind="WATCH_LOST", subject="account:personal", ref="r1"), T0, cfg=CFG)
        first = service.record_ack(conn, "r1", "ACK", now=T0 + timedelta(seconds=10), client_ref="click-1")
        again = service.record_ack(conn, "r1", "ACK", now=T0 + timedelta(seconds=11), client_ref="click-1")
        other = service.record_ack(conn, "r1", "ACK", now=T0 + timedelta(seconds=12), client_ref="click-2")
        plain = service.record_ack(conn, "r1", "ACK", now=T0 + timedelta(seconds=13))   # an older client: no reference
        acked = [r[0] for r in conn.execute("SELECT client_ref FROM alert_events WHERE action='ACKED' ORDER BY id")]
        acks = conn.execute("SELECT COUNT(*) FROM alert_acks").fetchone()[0]
        with pytest.raises(sqlite3.IntegrityError):   # the database itself refuses a duplicate, whoever writes it
            conn.execute("INSERT INTO alert_events (alert_id, at, action, client_ref) VALUES (?,?,?,?)",
                         (first["alert_id"], "x", "ACKED", "click-1"))
    assert "replayed" not in first and again["replayed"] is True and "replayed" not in other and "replayed" not in plain
    assert acked == ["click-1", "click-2", None] and acks == 3


def test_escalation_inside_the_cooldown_after_expiry_still_fires(store):
    with store.connect() as conn:
        service.report_in(conn, _fact(ref="e1"), T0, cfg=CFG)
        out = service.report_in(conn, _fact(ref="e2", severity="critical"), T0 + timedelta(seconds=700), cfg=CFG)
    assert out["decision"] == "ESCALATED"


def test_a_stop_hit_supersedes_the_open_stop_near_of_the_same_position(store):
    with store.connect() as conn:
        near = service.report_in(conn, _fact(ref="n1"), T0, cfg=CFG)
        service.report_in(conn, _fact(kind="STOP_HIT", severity="critical", ref="h1"), T0 + timedelta(seconds=5), cfg=CFG)
        row = service.get(conn, near["alert_id"])
    assert row["state"] == "RESOLVED" and row["resolve_reason"] == "SUPERSEDED"


def test_critical_is_never_suppressed(store):
    with store.connect() as conn:
        service.report_in(conn, _fact(kind="STOP_HIT", severity="critical", ref="s1"), T0, cfg=CFG)
        service.record_ack(conn, "s1", "ACK", now=T0)
        service._resolve(conn, alert_id("STOP_HIT", "pos:P-SIM-1", "2026-10-19"), T0, "POSITION_CLOSED", "test")
        out = service.report_in(conn, _fact(kind="STOP_HIT", severity="critical", ref="s2"), T0 + timedelta(seconds=1),
                                cfg=CFG)
    assert out["decision"] == "REFIRED"


def test_an_invalid_service_block_never_suppresses_an_alert():
    safe = service_config.load(Path("/nonexistent/alerts.yaml"))
    assert safe["error"] and safe["cooldown"]["default"] == 0.0 and safe["ttl"]["info"] == service_config.SAFE_TTL_SECONDS


# â”€â”€ (5) acks per alert id; (6) one read API, the same ids for every reader â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

def test_ack_by_alert_id_is_seen_under_every_key_and_a_refire_needs_a_new_ack(store, monkeypatch):
    _accept_personal(store, _personal("p-1", "TARGET_1_HIT"))
    (row,) = _alerts(store)
    acks = AlertAcks(Repository(store.database_path))
    acks.ack(row["alert_id"], kind="TARGET_1_HIT", source="desk")
    keyed = {a["key"]: a for a in acks.current(keys=[row["alert_id"], "p-1"])["acks"]}
    assert keyed[row["alert_id"]]["acked"] and keyed["p-1"]["acked"]        # the old per-event key too
    listing = {a["key"]: a for a in acks.current()["acks"]}
    assert listing[row["alert_id"]]["acked"] and listing[row["alert_id"]]["alert_id"] == row["alert_id"]
    with store.connect() as conn:
        assert conn.execute("SELECT alert_key FROM alert_acks").fetchall()[0][0] == row["alert_id"]
        assert service.get(conn, row["alert_id"])["state"] == "ACKED"
        # the alert ends and fires again later: the old acknowledgement does not cover the new firing
        service._resolve(conn, row["alert_id"], datetime.now(UTC), "CONDITION_CLEARED", "test")
        conn.execute("UPDATE alerts SET resolved_at=? WHERE alert_id=?",
                     ((datetime.now(UTC) - timedelta(hours=2)).isoformat(), row["alert_id"]))
    _accept_personal(store, _personal("p-2", "TARGET_1_HIT"))
    key2 = alert_key(row["alert_id"], 2)
    assert acks.current(keys=[key2])["acks"] == [] or not acks.current(keys=[key2])["acks"][0]["acked"]
    acks.ack(key2, source="web-shell")
    assert acks.current(keys=[key2])["acks"][0]["acked"]


def test_an_old_event_key_ack_lands_on_the_alert_and_a_critical_alert_is_never_snoozed(store):
    _accept_personal(store, _personal("p-crit", "STOP_HIT"))
    acks = AlertAcks(Repository(store.database_path))
    out = acks.ack("p-crit", source="web-shell")
    (row,) = _alerts(store)
    assert out["alert_key"] == row["alert_id"] and row["state"] == "ACKED"
    with pytest.raises(CriticalSnoozeRefused):
        acks.snooze(row["alert_id"], 5, kind="")         # the client mislabels the kind: the alert's tier decides


def test_the_read_api_and_the_monitor_feed_carry_the_same_ids(store):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from ideas.alerts.router import build_router
    _accept_personal(store, _personal("p-api", "STOP_NEAR"))
    acks = AlertAcks(Repository(store.database_path))
    app = FastAPI()
    app.include_router(build_router(store, acks))
    client = TestClient(app)
    body = client.get("/api/ideas/alerts").json()
    (item,) = body["items"]
    assert item["event_id"] == "p-api" and item["alert_key"] == item["alert_id"]
    assert item["data_as_of"].startswith("2026-10-19T03:59:57") and item["data_source"] == "kite_tick"
    with store.connect() as conn:
        shown = feed.annotate(conn, [{"event_id": "p-api", "event_at": "2026-10-19T04:00:00+00:00"}], datetime.now(UTC))
    assert shown[0]["alert_key"] == item["alert_key"]
    assert client.post(f"/api/ideas/alerts/{item['alert_id']}/ack", json={"source": "aiad"}).status_code == 200
    assert client.get("/api/ideas/alerts").json()["items"][0]["acked"] is True


def test_the_desk_and_the_app_shell_key_on_the_same_alert_ids():
    """desk-model groupAlerts (the desk's groups and acks) and alerts-fx classify (its effects, also used by the app
    shell's global alerts) give the same id for every server alert and every server-side Desk check."""
    node = shutil.which("node")
    assert node, "node is needed (fails closed)"
    out = subprocess.run([node, str(CORE / "tests" / "test_t911_alert_ids.js")], cwd=CORE, capture_output=True, text=True,
                         timeout=60)
    assert out.returncode == 0, out.stdout + out.stderr


# â”€â”€ (7) THIN option entries are entry alerts (owner 22 Oct 2026; replaced the T-976 / T-1247 watch-only rule) â”€

THIN_QUOTE = {"verdict": "THIN", "reasons": ["volume 13 lots below minimum 100"], "source": "KITE_LIVE",
              "as_of": "2026-10-21T05:12:20+00:00", "spread_pct": 1.2, "volume_lots": 13.0, "oi_lots": 900.0,
              "limits": {"max_spread_pct": 2.0, "min_volume_lots": 100.0, "min_oi_lots": 500.0}}


def test_a_thin_option_entry_fires_an_entry_alert_like_any_entry(store):
    """Owner 22 Oct 2026 (docs/DECISIONS.md: thin contracts approvable with a written reason, an entry alert again).
    Old code: a row whose save-time quote was THIN (payload.entry_liquidity) was born WATCH_ONLY and never fired."""
    import dataclasses
    assert "watch_only" not in {f.name for f in dataclasses.fields(Fact)}
    assert not hasattr(service, "withdraw_watch_only")
    store.inbox.accept(event_id="thin-1", source="IDEAS", category="OPTION_IDEA", title="NEW IDEA (SIMULATED)",
                       message="SIMULATED", symbol="XSIM", event_at=datetime.now(UTC).isoformat(),
                       payload={"idea_id": "I-SIM-THIN", "event_type": "NEW_IDEA", "kind": "OPTION",
                                "entry_liquidity": THIN_QUOTE})
    (row,) = _alerts(store)
    assert row["entry"] == 1 and row["state"] == "FIRING"
    with store.connect() as conn:
        refs = [dict(r) for r in conn.execute("SELECT decision FROM alert_refs WHERE producer_ref='thin-1'")]
    assert refs == [{"decision": "FIRED"}]


# â”€â”€ Desk checks server-side â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

def test_desk_checks_are_reported_with_one_id_and_clear_when_the_condition_clears(store):
    stale = [{"position_id": "P-SIM-9", "quote_stale": True, "quote_age_seconds": 200, "tradingsymbol": "X"}]
    with store.connect() as conn:
        preview = service.derived_view(conn, stale, T0)
        assert [p["kind"] for p in preview] == ["QUOTE_STALE"] and preview[0]["pending_write"]
        service.report_derived_in(conn, stale, T0)
        service.report_derived_in(conn, stale, T0 + timedelta(seconds=30))
        (row,) = [r for r in _alerts(store, conn) if r["kind"] == "QUOTE_STALE"]
        assert row["alert_id"] == preview[0]["alert_id"] and row["data_age_s"] == 200.0 and row["fire_no"] == 1
        fresh = [{"position_id": "P-SIM-9", "quote_stale": False, "quote_age_seconds": 2, "tradingsymbol": "X"}]
        service.report_derived_in(conn, fresh, T0 + timedelta(seconds=60))
        assert service.get(conn, row["alert_id"])["resolve_reason"] == "CONDITION_CLEARED"


def test_t1471_a_check_whose_position_closed_resolves_position_closed_and_unread_positions_clear_nothing(store):
    """T-1471: old code logged CONDITION_CLEARED for every open Desk check that did not hold, also when its position
    had closed (absent from the Tracker's list) and when the positions could not be read at all."""
    stale = [{"position_id": "P-SIM-7", "quote_stale": True, "quote_age_seconds": 200, "tradingsymbol": "X"},
             {"position_id": "P-SIM-8", "quote_stale": True, "quote_age_seconds": 200, "tradingsymbol": "Y"}]
    with store.connect() as conn:
        service.report_derived_in(conn, stale, T0)
        ids = {r["position_id"]: r["alert_id"] for r in _alerts(store, conn) if r["kind"] == "QUOTE_STALE"}
        assert set(ids) == {"P-SIM-7", "P-SIM-8"}
        # positions unreadable (None): the condition is unknown, nothing is resolved
        assert service.report_derived_in(conn, None, T0 + timedelta(seconds=30)) == {}
        assert all(service.get(conn, a)["state"] == "FIRING" for a in ids.values())
        # P-SIM-7 closed (gone from the list), P-SIM-8 closing: both end POSITION_CLOSED
        service.report_derived_in(conn, [{**stale[1], "closing": True}], T0 + timedelta(seconds=60))
        assert [service.get(conn, ids[p])["resolve_reason"] for p in ("P-SIM-7", "P-SIM-8")] == ["POSITION_CLOSED"] * 2


def test_server_approach_rules_match_the_desk(store):
    active = [{"position_id": "P1", "ltp": 104.5, "avg_price": 100.0, "current_stop": 90.0, "targets": [105.0, 120.0],
               "side": "BUY"},
              {"position_id": "P2", "ltp": 92.0, "avg_price": 100.0, "current_stop": 90.0, "targets": [110.0], "side": "BUY"}]
    got = sorted((f.kind, f.subject) for f in facts.derived(active, T0, CFG))
    assert got == [("STOP_APPROACHING", "pos:P2"), ("TARGET_APPROACHING", "pos:P1")]


CFG_H = service_config.parse({"service": {
    "ttl_seconds": {"critical": 259200, "action": 600, "info": 300}, "cooldown_seconds": {"default": 300},
    "derived": {"approach": {"stop_fraction": 0.25, "target_fraction": 0.15, "min_denominator_pct": 0.03}}},
    "approach_hysteresis": {"clear_margin": 0.05}})


def _desk_states(store, monkeypatch, ltps, **row):
    """Report the Desk checks for one position over a price sequence (one poll a minute); the alert_events actions
    that change the alert (a REFRESHED repeat of an open alert is left out)."""
    monkeypatch.setattr(service, "load_config", lambda: CFG_H)
    base = {"position_id": "P-SIM-H", "avg_price": 100.0, "side": "BUY", **row}
    with store.connect() as conn:
        for n, ltp in enumerate(ltps):
            service.report_derived_in(conn, [{**base, "ltp": ltp}], T0 + timedelta(seconds=60 * n))
        return [r[0] for r in conn.execute("SELECT action FROM alert_events WHERE action != 'REFRESHED' ORDER BY id")]


def test_t1248_target_approach_hysteresis_one_fire_no_flap(store, monkeypatch):
    """21 Oct 12:03:24 -> 12:04:26 DMART: TARGET_APPROACHING fired and cleared on one line. Gap share 0.14 / 0.16 /
    0.14 / 0.18 around the 0.15 line -> one FIRED, no clear; a real move away (0.25 > 0.15 + 0.05) -> cleared."""
    assert _desk_states(store, monkeypatch, [108.6, 108.4, 108.6, 108.2], targets=[110.0]) == ["FIRED"]
    assert _desk_states(store, monkeypatch, [107.5], targets=[110.0])[-1] == "RESOLVED"


def test_t1248_stop_approach_hysteresis_holds_on_and_through_the_line(store, monkeypatch):
    assert _desk_states(store, monkeypatch, [92.4, 92.6, 92.4, 89.9, 92.9], current_stop=90.0) == ["FIRED"]
    assert _desk_states(store, monkeypatch, [94.0], current_stop=90.0)[-1] == "RESOLVED"   # 0.40 > 0.25 + 0.05


def _desk_replay(store, monkeypatch, row, polls):
    """Replay recorded Desk polls ``[(IST "HH:MM:SS", ltp)]`` of one position through the worker pass; the alert_events
    actions that change the alert (REFRESHED repeats left out)."""
    monkeypatch.setattr(service, "load_config", lambda: CFG_H)
    ist = timezone(timedelta(hours=5, minutes=30))
    with store.connect() as conn:
        for hhmmss, ltp in polls:
            at = datetime.combine(row["day"], datetime.strptime(hhmmss, "%H:%M:%S").time(), tzinfo=ist)
            service.report_derived_in(conn, [{k: v for k, v in row.items() if k != "day"} | {"ltp": ltp}], at)
        return [r[0] for r in conn.execute("SELECT action FROM alert_events WHERE action != 'REFRESHED' ORDER BY id")]


# Real rows (levels, events and prices only; no account data). 22 Oct NIFTY26OCT22600PE pos:94f20d6088c42e09: Tracker
# STOP_HIT 09:40:08 IST at stop 147.45; the Desk fired STOP_APPROACHING 09:41:24 (ltp 147.85) and cleared it 09:41:55.
STOPPED_22OCT = {"day": datetime(2026, 10, 22).date(), "position_id": "P-SIM-22600PE", "side": "BUY", "avg_price": 160.45,
                 "current_stop": 147.45, "targets": [201.05, 240.45, 284.1],
                 "alerts": [{"type": "TRAIL_MOVED"}, {"type": "STOP_HIT"}]}
# 23 Oct NIFTY26OCT23000PE pos:eaa1bd0d1cd9b06c: Tracker TARGET_1_HIT 10:07:53, TARGET_2_HIT 10:15:45 (493.8); the Desk
# re-fired TARGET_APPROACHING for target 2 at 10:19:47 (ltp 485.5) and cleared it 10:20:50 when the price crossed it again.
TARGETS_23OCT = {"day": datetime(2026, 10, 23).date(), "position_id": "P-SIM-23000PE", "side": "BUY", "avg_price": 352.25,
                 "current_stop": 384.45, "targets": [427.35, 493.8, 561.4],
                 "alerts": [{"type": "TARGET_1_HIT"}, {"type": "TARGET_2_HIT"}]}


def test_t1248_no_stop_approaching_after_the_positions_own_stop_hit(store, monkeypatch):
    """Old code: FIRED 09:41:25 then RESOLVED 09:41:56 (31 s), 76 s after the position's STOP_HIT (quote tape prices)."""
    polls = [("09:40:54", 159.25), ("09:41:25", 148.65), ("09:41:56", 152.7), ("09:42:28", 142.8), ("09:42:58", 145.9)]
    assert _desk_replay(store, monkeypatch, STOPPED_22OCT, polls) == []


def test_t1248_no_target_approaching_for_a_target_already_hit(store, monkeypatch):
    """Old code: REFIRED/FIRED at 10:19:47 then RESOLVED 10:20:50 and SUPPRESSED 10:21:24 for a target already hit."""
    polls = [("10:19:15", 505.5), ("10:19:47", 485.5), ("10:20:19", 477.65), ("10:20:50", 494.1), ("10:21:24", 491.35),
             ("10:21:56", 472.9)]
    assert _desk_replay(store, monkeypatch, TARGETS_23OCT, polls) == []


def test_t1248_a_target_still_ahead_is_approached_as_before():
    """After TARGET_1_HIT only, 487.5 is 0.045 of the way left to target 2 (493.8): TARGET_APPROACHING level 2."""
    row = {**TARGETS_23OCT, "alerts": [{"type": "TARGET_1_HIT"}], "ltp": 487.5}
    (fact,) = facts.derived([row], T0, CFG_H)
    assert (fact.kind, fact.detail["level"], fact.detail["target"]) == ("TARGET_APPROACHING", 2, 493.8)
    assert facts.levels_reached({"alerts": [{"type": "TARGET_2_HIT"}, {"type": "x"}, "bad", {"type": "TARGET_X_HIT"}]}) == (False, 2)


def test_t1248_clear_margin_is_read_from_alerts_yaml_and_an_invalid_one_is_zero():
    assert service_config.load()["approach"]["clear_margin"] == 0.05
    assert service_config.clear_margin({"approach_hysteresis": {"clear_margin": "x"}}) == 0.0
    assert service_config.clear_margin({"approach_hysteresis": {"clear_margin": 1.5}}) == 0.0
    assert CFG["approach"]["clear_margin"] == 0.0                      # missing = the old single line


def test_the_approach_fractions_are_one_value_in_yaml_and_the_desk_copy():
    yaml_values = yaml.safe_load((CORE / "config" / "alerts.yaml").read_text(encoding="utf-8"))["service"]["derived"]["approach"]
    js = (CORE / "web" / "lib" / "desk-logic" / "alerts-fx.js").read_text(encoding="utf-8")
    m = re.search(r"approach: \{stop_fraction: ([\d.]+), target_fraction: ([\d.]+), min_denominator_pct: ([\d.]+)\}", js)
    assert m and [float(x) for x in m.groups()] == [yaml_values[k] for k in ("stop_fraction", "target_fraction",
                                                                                "min_denominator_pct")]


# â”€â”€ the guard: no other module creates alerts â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

WRITE = re.compile(r"\b(INSERT\s+(OR\s+\w+\s+)?INTO|UPDATE|DELETE\s+FROM|REPLACE\s+INTO)\s+"
                   r"(alerts|alert_events|alert_refs|alert_acks|alert_lifecycle|alert_updates|alert_sent_messages)\b",   # T-3549 / T-3554: one writer too
                   re.I)
EMIT = re.compile(r"""(\.change|\bnote)\(\s*[^)]*?["'](alert_raised|alert_acked)["']""")
ALLOWED = {"ideas/alerts/service.py"}


def _sources():
    for path in CORE.rglob("*"):
        rel = path.relative_to(CORE).as_posix()
        if path.suffix not in (".py", ".js", ".jsx", ".mjs", ".cjs") or not path.is_file():
            continue
        if any(part in rel.split("/") for part in ("node_modules", ".next", "tests", "__pycache__", ".venv")):
            continue
        if rel.startswith(("web/out", "Project insight")):
            continue
        yield rel, path


def test_no_module_other_than_the_service_writes_alert_rows_or_emits_alert_events():
    offenders = []
    for rel, path in _sources():
        if rel in ALLOWED:
            continue
        text = path.read_text(encoding="utf-8", errors="ignore")
        for m in WRITE.finditer(text):
            offenders.append(f"{rel}: {m.group(0)}")
        for m in EMIT.finditer(text):
            offenders.append(f"{rel}: emits {m.group(2)}")
    assert offenders == [], offenders


def test_the_guard_catches_a_second_writer(tmp_path):
    assert WRITE.search('conn.execute("INSERT OR IGNORE INTO alerts (alert_id) VALUES (?)")')
    assert WRITE.search("UPDATE alert_acks SET by='x'")
    assert EMIT.search('change_events.note(conn, bus, "alert_raised", [event_id])')
    assert EMIT.search("self.change_bus.change('alert_acked', [key])")
    assert not WRITE.search("CREATE TABLE IF NOT EXISTS alerts (")
