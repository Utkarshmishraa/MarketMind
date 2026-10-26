"""T-2037 (owner 26 Oct 2026): alerts of a closed position are history, snooze on screen, dismiss, quiet until new.
Every test fails on the code before T-2037: only the Desk checks resolved on a close (a personal STOP_HIT stayed FIRING
up to its 72 h TTL), there was no dismissal, no snooze to the session end, and a dismissed alert re-fired after its
cooldown. Every position, idea and price is SIMULATED; no Kite, no network, no orders."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from orchestrator.alerts import config as service_config
from orchestrator.alerts import service
from orchestrator.alerts.model import Fact
from orchestrator.ideas.store import IdeaStore

UTC = timezone.utc
T0 = datetime(2026, 10, 19, 4, 0, tzinfo=UTC)   # 09:30 IST, Monday 19 Oct 2026
CFG = service_config.parse({"service": {
    "ttl_seconds": {"critical": 259200, "action": 3600, "info": 1800},
    "cooldown_seconds": {"default": 300, "by_kind": {}},
    "derived": {"approach": {"stop_fraction": 0.25, "target_fraction": 0.15, "min_denominator_pct": 0.03}}},
    "alert_clear": {"absent_grace_seconds": 120}})


def _fact(kind, subject, severity="action", ref=None, at=T0, **kw) -> Fact:
    return Fact(kind=kind, subject=subject, severity=severity, producer="TEST", producer_ref=ref or f"{kind}:{subject}:{at}",
                at=at, **kw)


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setattr(service, "load_config", lambda: CFG)
    s = IdeaStore(tmp_path / "orchestrator.sqlite3", "LIVE")
    s.initialize()
    return s


def _open(conn, now) -> dict[str, dict]:
    return {a["alert_id"]: a for a in service.read(conn, open_only=True, now=now)}


def _two_positions(conn):
    """P-SIM-1 (linked to idea I-1) and P-SIM-2 (its own trade), each with open alerts."""
    ids = {}
    for name, fact in {
        "stop1": _fact("STOP_HIT", "pos:P-SIM-1", "critical", position_id="P-SIM-1", idea_id="I-1"),
        "near1": _fact("PLAN_EXIT_NEAR", "pos:P-SIM-1", position_id="P-SIM-1"),
        "early1": _fact("EARLY_EXIT_WARNING", "pos:P-SIM-1", position_id="P-SIM-1"),
        "idea1": _fact("IDEA_WITHDRAWN", "idea:I-1", "info", idea_id="I-1"),
        "stop2": _fact("STOP_HIT", "pos:P-SIM-2", "critical", position_id="P-SIM-2"),
        "near2": _fact("PLAN_EXIT_NEAR", "pos:P-SIM-2", position_id="P-SIM-2"),
    }.items():
        ids[name] = service.report_in(conn, fact, T0, cfg=CFG)["alert_id"]
    return ids


def test_alert_close_event_resolves_every_open_alert_of_the_position_and_its_idea(store):
    with store.connect() as conn:
        ids = _two_positions(conn)
        assert len(_open(conn, T0)) == 6
        at = T0 + timedelta(minutes=5)
        service.report_in(conn, _fact("PERSONAL_CLOSED", "pos:P-SIM-1", "info", at=at, position_id="P-SIM-1"), at, cfg=CFG)
        left = _open(conn, at)
        # the closed position leaves 0 open alerts (its own close notice included); the other position is untouched
        assert not [a for a in left.values() if a["position_id"] == "P-SIM-1" or a["subject"] == "pos:P-SIM-1"]
        assert ids["idea1"] not in left
        assert set(left) == {ids["stop2"], ids["near2"]}
        for key in ("stop1", "near1", "early1", "idea1"):
            row = service.get(conn, ids[key])
            assert (row["state"], row["resolve_reason"]) == ("RESOLVED", "POSITION_CLOSED")   # history, not deleted
        history = {a["alert_id"] for a in service.read(conn, open_only=False, day="2026-10-19", now=at)}
        assert {ids["stop1"], ids["near1"], ids["early1"], ids["idea1"]} <= history


def test_alert_close_spares_the_idea_alert_of_another_position(store):
    with store.connect() as conn:
        mine = service.report_in(conn, _fact("PLAN_EXIT_NEAR", "pos:P-SIM-1", position_id="P-SIM-1", idea_id="I-9"), T0,
                                 cfg=CFG)["alert_id"]
        other = service.report_in(conn, _fact("PLAN_EXIT_NEAR", "pos:P-SIM-3", position_id="P-SIM-3", idea_id="I-9"), T0,
                                  cfg=CFG)["alert_id"]
        service.resolve_position_closed(conn, "P-SIM-1", T0 + timedelta(minutes=1), "TEST")
        left = _open(conn, T0 + timedelta(minutes=1))
        assert mine not in left and other in left


def test_alert_close_via_the_inbox_close_event(store):
    """The Tracker's PERSONAL_CLOSED inbox row (the real path) clears the position's STOP_HIT."""
    def event(event_id, event_type):
        return {"event_id": event_id, "category": "PERSONAL_TRADE", "source": "PERSONAL", "event_type": event_type,
                "position_id": "P-SIM-1", "tradingsymbol": "XSIM26OCT100CE",
                "event_timestamp": datetime.now(UTC).isoformat(), "message": "SIMULATED"}
    for event_id, kind in (("e-stop", "STOP_HIT"), ("e-closed", "PERSONAL_CLOSED")):
        payload = event(event_id, kind)
        store.inbox.accept(event_id=event_id, source="TRACKER", category="PERSONAL_TRADE", title=f"{kind} (SIMULATED)",
                           message="SIMULATED", payload=payload, symbol="XSIM", event_at=payload["event_timestamp"],
                           status="ALERT_ONLY")
        if kind == "STOP_HIT":
            with store.connect() as conn:
                assert [a["kind"] for a in service.read(conn)] == ["STOP_HIT"]
    with store.connect() as conn:
        assert service.read(conn) == []
        reasons = {r[0] for r in conn.execute("SELECT resolve_reason FROM alerts WHERE kind='STOP_HIT'")}
        assert reasons == {"POSITION_CLOSED"}


def test_alert_close_when_the_positions_read_no_longer_holds_it(store):
    """Backstop: the worker pass's positions read (``active``) without P-SIM-1 clears its alerts that fired before the
    grace; an alert of a position opened after the read (fired inside the grace) is never cleared by it."""
    with store.connect() as conn:
        ids = _two_positions(conn)
        late = T0 + timedelta(minutes=10)
        fresh = service.report_in(conn, _fact("PLAN_EXIT_NEAR", "pos:P-NEW", position_id="P-NEW", at=late), late,
                                  cfg=CFG)["alert_id"]
        active = [{"key": "P-SIM-2", "position_id": "P-SIM-2", "closing": False}]
        service.report_derived_in(conn, active, late + timedelta(seconds=30))
        left = _open(conn, late + timedelta(seconds=30))
        assert set(left) == {ids["stop2"], ids["near2"], fresh}
        assert service.get(conn, ids["stop1"])["resolve_reason"] == "POSITION_CLOSED"
        assert service.report_derived_in(conn, None, late + timedelta(minutes=5)) == {}   # unreadable: nothing cleared
        assert fresh in _open(conn, late + timedelta(minutes=5))


def test_alert_close_grace_invalid_means_close_event_only():
    assert service_config.close_absent_grace({"alert_clear": {"absent_grace_seconds": "x"}}) is None
    assert service_config.close_absent_grace({}) is None
    assert service_config.close_absent_grace({"alert_clear": {"absent_grace_seconds": 120}}) == 120.0
    assert service_config.load()["close_absent_grace_s"] == 120.0   # config/alerts.yaml


# ── snooze on screen: 5 min, 15 min, until the session end (market_schedule) ───────────────────────────────────────

class _Clock:
    def __init__(self, now):
        self.now = now

    def __call__(self):
        return self.now


def _acks(tmp_path, now):
    from orchestrator.alert_acks import AlertAcks
    from orchestrator.storage import Repository
    clock = _Clock(now)
    return AlertAcks(Repository(tmp_path / "acks.sqlite3"), clock=clock, critical_events={"STOP_HIT"}), clock


def test_alert_snooze_until_session_end_reads_the_session_owner(tmp_path):
    import market_schedule
    acks, clock = _acks(tmp_path, T0)   # Monday 19 Oct 2026 09:30 IST, a verified session day
    sched = market_schedule.load()
    day = T0.astimezone(market_schedule.IST).date()
    end = sched.at(day, sched.trading_window(day)[1]).astimezone(UTC)
    row = acks.snooze("k-info", "session_end", kind="TARGET_1_HIT")
    assert row["snooze_until"] == end.isoformat()
    state = acks.current()
    assert state["snooze_session_end"] == end.isoformat()
    assert state["acks"][0]["snoozed"] is True and state["acks"][0]["snooze_until"] == end.isoformat()
    clock.now = end + timedelta(seconds=1)   # the session ended: the snooze lapsed on its own, none is offered
    state = acks.current()
    assert state["snooze_session_end"] is None and not [a for a in state["acks"] if a["snoozed"]]


@pytest.mark.parametrize("now", [T0 + timedelta(hours=8),                       # 17:30 IST, after the session
                                 datetime(2026, 10, 18, 4, 0, tzinfo=UTC)])     # Sunday
def test_alert_snooze_until_session_end_is_refused_off_market(tmp_path, now):
    from orchestrator.alert_acks import AckError
    acks, _ = _acks(tmp_path, now)
    with pytest.raises(AckError, match="no session"):
        acks.snooze("k", "session_end", kind="TARGET_1_HIT")
    assert acks.current()["snooze_session_end"] is None


def test_alert_snooze_critical_is_refused_but_ack_works(tmp_path):
    from orchestrator.alert_acks import CriticalSnoozeRefused
    acks, _ = _acks(tmp_path, T0)
    for minutes in (5, 15, "session_end"):
        with pytest.raises(CriticalSnoozeRefused):
            acks.snooze("k-crit", minutes, kind="STOP_HIT", tier="critical")
    assert acks.ack("k-crit", kind="STOP_HIT")["action"] == "ACK"


def test_alert_snooze_router_takes_session_end(tmp_path):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from orchestrator.alert_acks_router import build_router
    acks, _ = _acks(tmp_path, T0)
    app = FastAPI()
    app.include_router(build_router(acks))
    c = TestClient(app)
    body = {"kind": "TARGET_1_HIT"}
    assert c.post("/api/orchestrator/alerts/snooze", json={**body, "key": "a", "minutes": "session_end"}).status_code == 200
    assert c.post("/api/orchestrator/alerts/snooze", json={**body, "key": "b", "minutes": 15}).status_code == 200
    assert c.post("/api/orchestrator/alerts/snooze", json={**body, "key": "c", "minutes": "later"}).status_code == 400


# ── dismiss (DISMISSED: hidden, kept in history) and quiet until new ────────────────────────────────────────────────

def test_alert_dismiss_hides_keeps_history_and_acks_critical_on_a_position(store):
    with store.connect() as conn:
        ids = _two_positions(conn)
        at = T0 + timedelta(minutes=2)
        out = service.dismiss(conn, [ids["near1"], ids["idea1"], ids["stop1"], "no-such-alert"], by="owner",
                              source="web-shell", now=at)
        assert out == {"dismissed": [ids["near1"], ids["idea1"]], "acked": [ids["stop1"]], "skipped": ["no-such-alert"]}
        left = _open(conn, at)
        assert ids["near1"] not in left and ids["idea1"] not in left
        assert left[ids["stop1"]]["state"] == "ACKED"   # critical on an open position: acknowledged, never dismissed
        history = {a["alert_id"]: a for a in service.read(conn, open_only=False, day="2026-10-19", now=at)}
        row = history[ids["near1"]]
        assert (row["state"], row["dismissed_by"], row["dismissed_at"]) == ("DISMISSED", "owner", at.isoformat())
        events = [r[0] for r in conn.execute("SELECT action FROM alert_events WHERE alert_id=? ORDER BY id", (ids["near1"],))]
        assert events[-1] == "DISMISSED"
        # dismissing again changes nothing (no longer open)
        assert service.dismiss(conn, [ids["near1"]], now=at)["skipped"] == [ids["near1"]]


def test_alert_dismiss_router_and_acks(tmp_path, store, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from orchestrator.alert_acks import AlertAcks
    from orchestrator.alert_acks_router import build_router
    with store.connect() as conn:
        ids = _two_positions(conn)
    acks = AlertAcks(store, clock=_Clock(T0 + timedelta(minutes=1)), critical_events={"STOP_HIT"})
    app = FastAPI()
    app.include_router(build_router(acks))
    c = TestClient(app)
    res = c.post("/api/orchestrator/alerts/dismiss", json={"alert_ids": [ids["near2"], ids["stop2"]], "source": "web-shell"})
    assert res.status_code == 200
    assert res.json()["dismissed"] == [ids["near2"]] and res.json()["acked"] == [ids["stop2"]]
    assert c.post("/api/orchestrator/alerts/dismiss", json={"alert_ids": []}).status_code == 422


def test_alert_dismissed_never_refires_but_a_different_event_does(store):
    with store.connect() as conn:
        near = service.report_in(conn, _fact("PLAN_EXIT_NEAR", "pos:P-SIM-1", position_id="P-SIM-1"), T0, cfg=CFG)
        liq = service.report_in(conn, _fact("LIQUIDITY_WORSENED", "pos:P-SIM-1", position_id="P-SIM-1"), T0, cfg=CFG)
        service.dismiss(conn, [near["alert_id"], liq["alert_id"]], now=T0 + timedelta(minutes=1))
        # long after the cooldown, the same kind on the same subject is quiet (the liquidity re-alert included)
        later = T0 + timedelta(hours=2)
        for kind in ("PLAN_EXIT_NEAR", "LIQUIDITY_WORSENED"):
            out = service.report_in(conn, _fact(kind, "pos:P-SIM-1", at=later, ref=f"{kind}:again",
                                                position_id="P-SIM-1"), later, cfg=CFG)
            assert out["decision"] == "SUPPRESSED" and "dismissed" in out["reason"]
            assert out["state"] == "DISMISSED"
        assert service.preview(conn, _fact("PLAN_EXIT_NEAR", "pos:P-SIM-1", at=later), later, CFG) is None
        # a different event on the subject, and a new position, raise a fresh alert
        other = service.report_in(conn, _fact("TARGET_1_HIT", "pos:P-SIM-1", at=later, position_id="P-SIM-1"), later,
                                  cfg=CFG)
        new = service.report_in(conn, _fact("PLAN_EXIT_NEAR", "pos:P-SIM-9", at=later, position_id="P-SIM-9"), later,
                                cfg=CFG)
        assert other["decision"] == "FIRED" and new["decision"] == "FIRED"
        assert set(_open(conn, later)) == {other["alert_id"], new["alert_id"]}


def test_alert_dismissed_info_still_escalates():
    """A rise in severity is a new event (money at risk is never kept quiet by an earlier dismissal)."""
    from orchestrator.alerts.model import decide
    row = {"state": "RESOLVED", "resolve_reason": "DISMISSED", "severity": "info", "expires_at": None,
           "resolved_at": T0.isoformat()}
    assert decide(row, _fact("STOP_HIT", "idea:I-1", "action"), T0 + timedelta(hours=1), CFG)[0] == "ESCALATED"
    assert decide(row, _fact("STOP_HIT", "idea:I-1", "info"), T0 + timedelta(hours=1), CFG)[0] == "SUPPRESSED"
