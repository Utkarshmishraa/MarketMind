"""T-2126: a watchdog service incident is ONE critical alert of the one alert service, follows its stage, and resolves
by itself when the service is healthy again. Old code: no producer read the watchdog's incidents (no ops_facts, no
SERVICE_DOWN kind), so a down or restarted service raised nothing in the alert box. Fixed clock; every row SIMULATED."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest

from orchestrator.alerts import feed, ops_facts, service
from orchestrator.alerts.kinds import spec_kind_of
from orchestrator.ideas import read_views
from orchestrator.ideas.store import IdeaStore

UTC = timezone.utc
T0 = datetime(2026, 10, 28, 12, 32, tzinfo=UTC)   # 18:02 IST, SIMULATED


@pytest.fixture
def store(tmp_path):
    s = IdeaStore(tmp_path / "orchestrator.sqlite3", "LIVE")
    s.initialize()
    return s


def incident(stage="restarted", service_name="trades", **over):
    return {"id": f"{service_name}-2026-10-28T12:30:00+00:00", "service": service_name, "kind": "container",
            "stage": stage, "since": "2026-10-28T12:30:00+00:00", "restarted": stage == "restarted",
            "restarted_at": "2026-10-28T12:32:00+00:00" if stage == "restarted" else None,
            "restarted_by": "watchdog" if stage == "restarted" else None, "capture": False, "restart_offer": True,
            "reason": "unhealthy for 3 runs", "updated_at": "2026-10-28T12:32:00+00:00", **over}


def body(*incidents, at=T0):
    return {"schema": ops_facts.SCHEMA, "checked_at": at.isoformat(), "in_session": False, "incidents": list(incidents)}


def watchdog_alerts(conn, now, open_only=True):
    return [a for a in service.read(conn, open_only=open_only, now=now) if a["producer"] == "watchdog"]


def test_incident_is_one_critical_alert_with_what_failed_and_no_repeat(store):
    with store.connect() as conn:
        assert ops_facts.report_ops_in(conn, body(incident()), T0)["fired"] == 1
        for i in range(1, 6):   # the worker pass runs every 30 s: the same incident never fires again
            assert ops_facts.report_ops_in(conn, body(incident(), at=T0 + timedelta(seconds=30 * i)),
                                           T0 + timedelta(seconds=30 * i))["fired"] == 0
        (alert,) = watchdog_alerts(conn, T0 + timedelta(minutes=3))
    assert alert["kind"] == "SERVICE_DOWN" and alert["severity"] == "critical" and alert["fire_no"] == 1
    assert alert["title"] == "Trades service down - restarted 18:02"
    assert alert["detail"]["what"] == "unhealthy for 3 runs" and alert["detail"]["restarted"] is True
    assert spec_kind_of("SERVICE_DOWN") == "service_failure"


def test_restart_failed_moves_the_same_alert_and_alerts_again(store):
    with store.connect() as conn:
        ops_facts.report_ops_in(conn, body(incident()), T0)
        (first,) = watchdog_alerts(conn, T0)
        service.record_ack(conn, first["alert_key"], "ACK", now=T0 + timedelta(seconds=20))
        later = T0 + timedelta(minutes=2)
        out = ops_facts.report_ops_in(conn, body(incident("restart_failed", reason="docker restart failed"), at=later), later)
        (alert,) = watchdog_alerts(conn, later)
    assert out["restaged"] == 1 and alert["alert_id"] == first["alert_id"]
    assert alert["title"] == "Trades service down - restart failed: tap Restart"
    assert alert["fire_no"] == 2 and alert["acked"] is False and alert["state"] == "FIRING"   # needs you again


def test_resolved_when_healthy_and_a_later_problem_is_a_new_alert(store):
    with store.connect() as conn:
        ops_facts.report_ops_in(conn, body(incident()), T0)
        healthy = T0 + timedelta(minutes=2)
        assert ops_facts.report_ops_in(conn, body(at=healthy), healthy)["resolved"] == 1
        assert watchdog_alerts(conn, healthy) == []
        (old,) = watchdog_alerts(conn, healthy, open_only=False)
        assert old["state"] == "RESOLVED"
        again = T0 + timedelta(minutes=40)
        nxt = incident("down", id="trades-2026-10-28T13:10:00+00:00", since="2026-10-28T13:10:00+00:00")
        assert ops_facts.report_ops_in(conn, body(nxt, at=again), again)["fired"] == 1
        (new,) = watchdog_alerts(conn, again)
    assert new["alert_id"] != old["alert_id"] and new["title"] == "Trades service down: tap Restart"


def test_dismissed_incident_stays_quiet_and_a_stale_watchdog_changes_nothing(store):
    with store.connect() as conn:
        ops_facts.report_ops_in(conn, body(incident()), T0)
        (alert,) = watchdog_alerts(conn, T0)
        service.dismiss(conn, [alert["alert_key"]], now=T0 + timedelta(seconds=10))
        later = T0 + timedelta(minutes=1)
        assert ops_facts.report_ops_in(conn, body(incident("budget_exhausted"), at=later), later)["fired"] == 0
        assert watchdog_alerts(conn, later) == []
        stale = T0 + timedelta(hours=1)
        assert "skipped" in ops_facts.report_ops_in(conn, body(incident("down", id="x-1"), at=T0), stale)
        assert ops_facts.report_ops_in(conn, None, stale) == {"skipped": "no service-alerts.json from the watchdog"}
        assert watchdog_alerts(conn, stale) == []


def test_collector_in_session_says_no_restart_and_the_shell_view_carries_the_block(store):
    collector = incident("restart_failed", service_name="live-signals", capture=True, restart_offer=False)
    with store.connect() as conn:
        ops_facts.report_ops_in(conn, body(collector), T0)
        (row,) = [r for r in feed.service_only(conn, T0) if r["event_type"] == "SERVICE_DOWN"]
    assert row["title"] == "Live price collector service down - restart failed: restart it by hand after the session"
    assert row["service"]["restart_offer"] is False and row["service"]["capture"] is True
    assert row["service"]["service"] == "live-signals" and row["category"] == "SERVICE"
    shown = read_views.alerts_view({"alerts": [row]})["alerts"][0]
    assert shown["service"] == row["service"] and shown["event_type"] == "SERVICE_DOWN"


def test_worker_pass_reads_the_watchdog_file(store, tmp_path):
    (tmp_path / ops_facts.ALERTS_FILE).write_text(json.dumps(body(incident())), encoding="utf-8")
    assert ops_facts.report_from_watchdog(store, T0, state_dir=tmp_path)["fired"] == 1
    assert ops_facts.report_from_watchdog(store, T0, state_dir=tmp_path / "missing")["skipped"]
    with store.connect() as conn:
        assert len(watchdog_alerts(conn, T0)) == 1


def test_t2132_service_down_is_critical_whatever_you_hold():
    """Old code: tier_of() gave CRITICAL only to held positions, so SERVICE_DOWN was INFO: the Dashboard's critical count
    and the tab-title counter (sound.tab_title_counts: critical) missed a down service."""
    from orchestrator import alert_acks, alert_budget
    cfg = alert_budget.load_config()
    row = {"event_type": "SERVICE_DOWN", "category": "watchdog", "status": "ALERT_ONLY", "event_at": T0.isoformat()}
    assert alert_budget.tier_of(row, cfg) == "critical"
    assert alert_budget.compute_stats([row], T0, cfg)["by_tier"]["critical"] == 1
    assert "SERVICE_DOWN" in alert_acks._critical_events()   # never snoozable
