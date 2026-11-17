"""T-1187: every in-app notification kind of spec 7.6 has a producer in the one alert service, driven through the real
producer paths. Before T-1187 signal invalidation (IDEA_CANCELLED reason UNDERLYING_INVALIDATION) was an unnamed
IDEA_CANCELLED alert and monitoring failure had no producer. Every value is SIMULATED; no Kite, no network, no orders."""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

import pytest

from ideas.alerts import facts, ops_facts, service
from ideas.alerts.kinds import SPEC_7_6, spec_kind_of
from ideas.ideas import monitor, monitor_build
from ideas.ideas.store import IdeaStore

UTC = timezone.utc
T0 = datetime(2026, 10, 19, 4, 0, tzinfo=UTC)   # 09:30 IST, SIMULATED
CFG = {"approach": {"stop_fraction": 0.25, "target_fraction": 0.15, "min_denominator_pct": 0.03, "clear_margin": 0.0}}


@pytest.fixture
def store(tmp_path):
    s = IdeaStore(tmp_path / "orchestrator.sqlite3", "LIVE")
    s.initialize()
    return s


def _row(kind, category="PERSONAL_TRADE", status="ALERT_ONLY", **payload):
    return {"event_id": f"ev-{kind}-{category}", "source": "TRACKER", "category": category, "status": status,
            "event_at": T0.isoformat(), "payload": {"event_type": kind, "position_id": "P-SIM-1", **payload}}


def _inbox_kinds() -> set[str]:
    rows = [_row(k) for k in ("PERSONAL_OPENED", "TRAIL_MOVED", "STOP_TRAILED", "STOP_TO_COST", "USER_STOP_MOVED",
                              "EARLY_EXIT_WARNING", "TARGET_1_HIT", "TARGET_2_HIT", "TARGET_3_HIT", "TARGET_HIT",
                              "STOP_NEAR", "STOP_HIT", "TRAILING_STOP_HIT", "WATCH_LOST", "PULLBACK_READ",
                              "PULLBACK_HOLDING", "PULLBACK_FAILING", "PULLBACK_UNCLEAR")]
    rows += [_row(k, "OPTION_IDEA", "PENDING_APPROVAL", idea_id="I-SIM") for k in ("IDEA", "NEW_IDEA", "ACTIVATED")]
    rows.append(_row("NOT_OFFERED", "OPTION_IDEA", "ALERT_ONLY", idea_id="I-SIM", position_id=None))   # T-3110
    rows.append(_row("IDEA_CANCELLED", "OPTION_IDEA", idea_id="I-SIM", position_id=None,
                     detail={"reason": "UNDERLYING_INVALIDATION", "invalidation": 100.0, "underlying": 99.0}))
    return {f.kind for f in (facts.from_inbox(r, None, T0) for r in rows) if f is not None}


def _derived_kinds() -> set[str]:
    rows = [{"position_id": "A", "side": "BUY", "ltp": 101, "avg_price": 100, "stop": 98, "targets": [120],
             "quote_age_seconds": 2},
            {"position_id": "B", "side": "BUY", "ltp": 118, "avg_price": 100, "stop": 90, "targets": [120],
             "quote_age_seconds": 2},
            {"position_id": "C", "quote_stale": True, "quote_age_seconds": 400}]
    return {f.kind for f in facts.derived(rows, T0, CFG)}


def _liquidity_kinds() -> set[str]:
    """T-1335: the liquidity watch (a thin open leg worsens; it clears and improves)."""
    limits = {"max_spread_pct": 2.0, "min_volume_lots": 100, "min_oi_lots": 500}
    thin = {"verdict": "THIN", "bid": 9.0, "spread_pct": 5.0, "volume_lots": 500, "oi_lots": 900, "limits": limits}
    ok = {"verdict": "OK", "bid": 9.9, "spread_pct": 1.0, "volume_lots": 500, "oi_lots": 900, "limits": limits}
    cfg = {"liquidity": {"clear_margin": 0.1}}
    worse, _ = facts.liquidity_watch([{"subject": "pos:A", "position_id": "A", "quote": thin, "fresh": True}], T0, cfg)
    opened = frozenset(f.alert_id for f in worse)
    better, _ = facts.liquidity_watch([{"subject": "pos:A", "position_id": "A", "quote": ok, "fresh": True}], T0, cfg, opened)
    return {f.kind for f in worse + better}


def test_every_spec_kind_has_a_producer_and_every_produced_kind_is_mapped(store):
    with store.connect() as conn:
        out = service.report_monitoring_in(conn, ["PASS_FAILED"], T0)
        monitored = service.get(conn, out["alert_id"])["kind"]
        # T-1041: a link moving to ENTERED
        entry = service.report_entry_detected_in(conn, {"link_id": "L-SIM", "entered_at": T0.isoformat()}, T0)
        entered = service.get(conn, entry["alert_id"])["kind"]
        # T-1040: a tracked trade still open after its plan ended
        late = service.report_plan_exit_overdue_in(conn, {"link_id": "L-SIM"}, "PLAN_STOP", T0, T0 + timedelta(hours=1))
        overdue = service.get(conn, late["alert_id"])["kind"]
        # T-2111: a Desk row becoming TAKE (T-3549: after the lifecycle's confirmation step, here one pass)
        take = {"event_id": "ev-take", "payload": {"idea_id": "I-SIM"}, "desk_action": "TAKE"}
        service.lifecycle_in(conn, [(take, "take")], T0,
                             cfg={"confirm_passes": 1, "confirm_seconds": 0.0, "confirm_lane": True, "error": None})
        ready = service.get(conn, next(iter(service.ready_alerts(conn, "2026-10-19").values()))["alert_key"])["kind"]
        # T-2126: a watchdog service incident (alerts/ops_facts.py)
        down = {"id": "trades-SIM", "service": "trades", "kind": "container", "stage": "down", "since": T0.isoformat()}
        ops_facts.report_ops_in(conn, {"schema": ops_facts.SCHEMA, "checked_at": T0.isoformat(), "incidents": [down]}, T0)
        served = {a["kind"] for a in service.read(conn, now=T0) if a["producer"] == ops_facts.WATCHDOG}
        # T-3190: a capture loss (alerts/ops_facts.report_capture_in), its own kind
        loss = {"session": "2026-11-06", "verdict": "LOSS", "plain": "SIMULATED Data lost.",
                "indices": {"absent": [], "lost": {}, "minutes_each": 360},
                "stocks": {"absent": ["SIMA"], "lost": {}, "minutes_each": 360}}
        ops_facts.report_capture_in(conn, loss, T0)
        served |= {a["kind"] for a in service.read(conn, now=T0) if a["kind"] == "CAPTURE_LOSS"}
        # T-3612: a Strategy idea (ideas/ideas/strategy_ideas/post.py), its own INFO kind
        from ideas.ideas.strategy_ideas import post as strategy_post
        strategy_post.report(conn, {"underlying": "NIFTY", "template": "IRON_CONDOR", "priced_at": None},
                             {"label": "Strategy idea · NIFTY iron condor"}, T0)
        served |= {a["kind"] for a in service.read(conn, now=T0) if a["kind"] == "STRATEGY_IDEA"}
        # T-3353: the external backup drive not attached (ideas/alerts/backup_drive.py), its own data kind
        from ideas.alerts import backup_drive
        backup_drive.report_drive_in(conn, {"drive": "E:", "attached": False, "missing_since": T0.isoformat(),
                                            "checked_at": T0.isoformat()}, T0)
        served |= {a["kind"] for a in service.read(conn, now=T0) if a["producer"] == backup_drive.PRODUCER}
        # T-3738: an official news source silent in session (ideas/alerts/news_sources.py)
        from ideas.alerts import news_sources
        quiet = {"source_id": "sebi-updates", "name": "SEBI updates", "tier": "OFFICIAL", "state": "ENABLED",
                 "last_items_at": None}
        news_sources.report_sources_in(conn, {"sources": [quiet]}, T0 + timedelta(hours=2))
        served |= {a["kind"] for a in service.read(conn, now=T0 + timedelta(hours=2))
                   if a["producer"] == news_sources.PRODUCER}
    produced = _inbox_kinds() | _derived_kinds() | {monitored, entered, overdue, ready} | _liquidity_kinds() | served
    covered = {spec_kind_of(k) for k in produced}
    missing = sorted(set(SPEC_7_6) - covered)
    assert not missing, f"spec 7.6 kinds without a producer: {missing}"
    unmapped = sorted(k for k in produced if spec_kind_of(k) is None)
    assert not unmapped, f"produced kinds not in alerts/kinds.SPEC_7_6: {unmapped}"


def test_invalidation_is_its_own_kind_and_other_cancellations_are_not():
    fact = facts.from_inbox(_row("IDEA_CANCELLED", "OPTION_IDEA", idea_id="I-SIM", position_id=None,
                                 detail={"reason": "UNDERLYING_INVALIDATION", "invalidation": 100.0}), None, T0)
    assert fact.kind == "SIGNAL_INVALIDATED" and fact.subject == "idea:I-SIM"
    assert fact.detail["reason"] == "UNDERLYING_INVALIDATION" and fact.detail["invalidation"] == 100.0
    other = facts.from_inbox(_row("IDEA_CANCELLED", "OPTION_IDEA", idea_id="I-SIM", detail={"reason": "OTHER"}), None, T0)
    assert other.kind == "IDEA_CANCELLED"


def test_monitoring_failure_fires_once_refreshes_then_resolves_on_a_healthy_pass(store, caplog):
    caplog.set_level(logging.INFO)
    with store.connect() as conn:
        first = service.report_monitoring_in(conn, ["POSITIONS_UNREADABLE"], T0)
        again = service.report_monitoring_in(conn, ["POSITIONS_UNREADABLE"], T0 + timedelta(minutes=1))
        healthy = service.report_monitoring_in(conn, [], T0 + timedelta(minutes=2))
        quiet = service.report_monitoring_in(conn, [], T0 + timedelta(minutes=3))
    assert (first["decision"], again["decision"], healthy["decision"], quiet["decision"]) == (
        "FIRED", "REFRESHED", "RESOLVED", "NOOP")
    assert first["alert_id"] == again["alert_id"] == healthy["alert_id"]   # deduplicated: one alert per session
    fired = [r.getMessage() for r in caplog.records if r.getMessage().startswith("alert_fired")]
    assert fired == [f"alert_fired kind=MONITORING_FAILED subject=monitor:desk severity=action decision=FIRED "
                     f"producer=MONITOR alert_id={first['alert_id']}"]
    assert [r.getMessage() for r in caplog.records if r.getMessage().startswith("monitoring_recovered")]


def test_monitor_pass_causes():
    class Links:
        def __init__(self, links):
            self._links = links

        def links(self, states=None):
            return self._links
    approved = {"link": {"idea_id": "I"}, "quote_stale": True}
    assert monitor_build.monitoring_causes(Links([{"state": "ENTERED"}]), {"active": None}, "tracker down") == [
        "POSITIONS_UNREADABLE"]
    assert monitor_build.monitoring_causes(Links([]), {"active": None}, "tracker down") == []
    assert monitor_build.monitoring_causes(Links([]), {"active": [approved]}, None) == ["APPROVED_DATA_STALE"]
    # one stale approved trade among fresh ones is QUOTE_STALE (its own Desk check), not a monitoring failure
    assert monitor_build.monitoring_causes(Links([]), {"active": [approved, {**approved, "quote_stale": False}]}, None) == []


def test_a_failed_worker_pass_reports_a_monitoring_failure(store, monkeypatch):
    import asyncio

    from ideas.ideas import early_exit

    async def boom(*_a, **_k):
        raise RuntimeError("SIMULATED")

    class Stop(Exception):
        pass

    async def sleep(_s):
        raise Stop
    monkeypatch.setattr(early_exit, "run_once", boom)
    with pytest.raises(Stop):
        asyncio.run(early_exit.worker(store, None, interval_seconds=1, sleep=sleep))
    with store.connect() as conn:
        rows = service.read(conn, open_only=True)
    assert [(r["kind"], r["subject"]) for r in rows] == [("MONITORING_FAILED", "monitor:desk")]


def test_desk_monitoring_state_changes_are_one_line_each(store, caplog):
    caplog.set_level(logging.INFO)
    item = {"event_id": "ev-sim-1", "category": "OPTION_IDEA", "payload": {"idea_id": "I-SIM", "symbol": "NIFTY"}}
    link = store.create_link(item, {"contract": {"tradingsymbol": "NIFTYSIM100CE"}}, T0.isoformat(), None, "2026-10-19")
    store.transition_link(link["link_id"], "ENTERED", only_from=("WAITING_ENTRY",), reason="auto link",
                          at=(T0 + timedelta(minutes=5)).isoformat(), position_id="P-SIM-1", basis="AUTO_SYMBOL")
    store.transition_link(link["link_id"], "CLOSED", only_from=("ENTERED",), reason="position closed",
                          at=(T0 + timedelta(minutes=30)).isoformat())
    lines = [r.getMessage() for r in caplog.records if r.getMessage().startswith("desk_monitoring")]
    assert lines == [
        'desk_monitoring idea_id=I-SIM symbol=NIFTYSIM100CE from_state=new to_state=approved reason="approved"',
        'desk_monitoring idea_id=I-SIM symbol=NIFTYSIM100CE from_state=approved to_state=monitoring reason="auto link"',
        'desk_monitoring idea_id=I-SIM symbol=NIFTYSIM100CE from_state=monitoring to_state=closed reason="position closed"']


def test_t1270_the_monitor_feed_carries_both_service_kinds_for_the_desk(store):
    """T-1270: the Desk reads the monitor feed. An invalidated idea's feed row kept its inbox type IDEA_CANCELLED and a
    monitoring failure (no inbox row) never reached the feed, so the Desk could not show either kind. The feed now
    carries the service's kind, severity and detail, and lists the service-only MONITORING_FAILED alert. Read-only."""
    from ideas.alerts import feed
    row = _row("IDEA_CANCELLED", "OPTION_IDEA", idea_id="I-SIM", position_id=None,
               detail={"reason": "UNDERLYING_INVALIDATION", "invalidation": 100.0, "underlying": 99.0})
    now = T0 + timedelta(minutes=1)
    with store.connect() as conn:
        service.report_in(conn, facts.from_inbox(row, None, T0), T0)
        service.report_monitoring_in(conn, ["POSITIONS_UNREADABLE"], T0)
        shown = feed.annotate(conn, [{"event_id": row["event_id"], "event_type": "IDEA_CANCELLED",
                                      "event_at": T0.isoformat()}], now)
        again = feed.annotate(conn, [], now)
        service.report_monitoring_in(conn, [], now)   # a healthy pass resolves it: it leaves the feed
        healed = feed.annotate(conn, [], now)
    by_kind = {r["kind"]: r for r in shown}
    assert set(by_kind) == {"SIGNAL_INVALIDATED", "MONITORING_FAILED"}
    inv = by_kind["SIGNAL_INVALIDATED"]
    assert inv["event_type"] == "IDEA_CANCELLED" and inv["alert_detail"]["invalidation"] == 100.0 and inv["alert_key"]
    mon = by_kind["MONITORING_FAILED"]
    assert mon["event_type"] == "MONITORING_FAILED" and mon["severity"] == "action" and mon["alert_key"]
    assert mon["alert_detail"]["causes"] == ["POSITIONS_UNREADABLE"] and mon["status"] == "ALERT_ONLY"
    assert [r["kind"] for r in again] == ["MONITORING_FAILED"] and healed == []
