"""T-283 / D-25: server-side alert ack + snooze (append-only, CRITICAL never snoozed, snooze expires), the calendar-driven
session mode, the router, the idempotent migration and the dashboard wiring. No Kite, no network, no orders."""
from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from orchestrator import session_mode
from orchestrator.alert_acks import AckError, AlertAcks, CriticalSnoozeRefused
from orchestrator.session import IST, MarketSessionEngine
from orchestrator.storage import Repository

DASH = Path(__file__).resolve().parents[1] / "dashboard"
CRIT = {"STOP_HIT", "LIMIT_LOSS_EXIT"}


class Clock:
    def __init__(self):
        self.now = datetime(2026, 10, 6, 5, 0, tzinfo=timezone.utc)

    def __call__(self):
        return self.now


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def repo(tmp_path):
    return Repository(tmp_path / "o.sqlite3")


@pytest.fixture
def acks(repo, clock):
    return AlertAcks(repo, clock=clock, critical_events=CRIT)


def test_ack_survives_a_new_instance_and_is_an_event(repo, clock, acks):
    acks.ack("k1", symbol="NIFTY", kind="TARGET_HIT", source="phone")
    other = AlertAcks(repo, clock=clock, critical_events=CRIT)     # a reload / the desktop reading what the phone wrote
    state = other.current(events=True)
    assert [a["key"] for a in state["acks"]] == ["k1"] and state["acks"][0]["acked"] is True
    assert state["acks"][0]["source"] == "phone" and state["acks"][0]["acked_at"].startswith("2026-10-06T05:00")
    assert len(state["events"]) == 1 and state["events"][0]["action"] == "ACK"


def test_every_ack_is_kept_never_overwritten(acks, clock):
    acks.ack("k1", kind="X")
    clock.now += timedelta(minutes=1)
    acks.ack("k1", kind="X")
    assert len(acks.current(events=True)["events"]) == 2 and len(acks.current()["acks"]) == 1


def test_snooze_expires_on_its_own(acks, clock):
    acks.snooze("k2", 5, symbol="X", kind="TARGET_HIT")
    assert acks.current()["acks"][0]["snoozed"] is True
    clock.now += timedelta(minutes=6)
    state = acks.current()["acks"][0]
    assert state["snoozed"] is False and state["snooze_until"] is None


@pytest.mark.parametrize("kind,tier", [("STOP_HIT", None), ("limit_loss_exit", "action"), ("WHATEVER", "critical")])
def test_critical_alert_is_never_snoozed_even_if_mislabelled(acks, kind, tier):
    with pytest.raises(CriticalSnoozeRefused):
        acks.snooze("k3", 5, kind=kind, tier=tier)
    assert acks.current()["acks"] == []
    acks.ack("k3", kind=kind, tier=tier)                           # ... but it can be acknowledged
    assert acks.current()["acks"][0]["acked"] is True


def test_critical_snooze_row_found_in_the_db_is_ignored(repo, acks, clock):
    acks.ensure()
    with repo.connect() as c:                                      # e.g. written by an older / hand-edited client
        c.execute("INSERT INTO alert_acks (alert_key, kind, action, acked_at, snooze_until) VALUES ('k4','STOP_HIT','SNOOZE',?,?)",
                  (clock.now.isoformat(), (clock.now + timedelta(hours=1)).isoformat()))
    assert acks.current()["acks"][0]["snoozed"] is False


def test_validation(acks, monkeypatch):
    with pytest.raises(AckError):
        acks.ack("")
    with pytest.raises(AckError):
        acks.ack("x" * 201)
    with pytest.raises(AckError):
        acks.snooze("k", 7, kind="TARGET_HIT")                     # not an allowed length
    monkeypatch.setenv("ALERT_SNOOZE_MINUTES", "10,30")
    acks.snooze("k", 30, kind="TARGET_HIT")


def test_migration_is_idempotent_and_keeps_rows(repo, clock):
    a = AlertAcks(repo, clock=clock, critical_events=CRIT)
    a.ack("k1")
    AlertAcks(repo, clock=clock, critical_events=CRIT).ensure()
    AlertAcks(repo, clock=clock, critical_events=CRIT).ensure()
    with repo.connect() as c:
        assert c.execute("SELECT COUNT(*) FROM alert_acks").fetchone()[0] == 1
        assert c.execute("PRAGMA journal_mode").fetchone()[0].lower() == "wal"


def test_an_acknowledgement_never_expires_and_is_found_by_event_id(acks, clock):   # T-366 (X4a): no 36-hour limit
    acks.ack("friday-stop", kind="STOP_HIT")
    clock.now += timedelta(hours=40)   # Monday morning
    assert [a["key"] for a in acks.current()["acks"]] == ["friday-stop"] and acks.current()["acks"][0]["acked"] is True
    only = acks.current(keys=["friday-stop", "unknown"])["acks"]
    assert [a["key"] for a in only] == ["friday-stop"]
    clock.now += timedelta(days=30)
    assert acks.current(keys=["friday-stop"])["acks"][0]["acked"] is True


def test_an_old_snooze_still_expires_and_the_event_listing_stays_bounded(acks, clock):
    acks.snooze("n", 5, kind="STOP_NEAR")
    acks.ack("old")
    clock.now += timedelta(hours=40)
    state = {a["key"]: a for a in acks.current(events=True)["acks"]}
    assert "n" not in state and state["old"]["acked"] is True   # the expired snooze is gone, the ack remains
    assert acks.current(events=True)["events"] == []   # the optional raw event listing is still the recent window


def test_router_endpoints(acks):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from orchestrator.alert_acks_router import build_router
    app = FastAPI()
    app.include_router(build_router(acks))
    c = TestClient(app)
    assert c.post("/api/orchestrator/alerts/ack", json={"key": "a", "symbol": "NIFTY", "kind": "TARGET_HIT"}).json()["ok"] is True
    assert c.post("/api/orchestrator/alerts/snooze", json={"key": "b", "kind": "TARGET_HIT", "minutes": 15}).status_code == 200
    assert c.post("/api/orchestrator/alerts/snooze", json={"key": "c", "kind": "STOP_HIT", "minutes": 5}).status_code == 409
    assert c.post("/api/orchestrator/alerts/snooze", json={"key": "c", "kind": "X", "minutes": 99}).status_code == 400
    assert c.post("/api/orchestrator/alerts/ack", json={"symbol": "no key"}).status_code == 422
    body = c.get("/api/orchestrator/alerts/acks").json()
    assert {a["key"] for a in body["acks"]} == {"a", "b"} and body["snooze_minutes"] == [5, 15]
    assert c.get("/api/orchestrator/session/mode").json()["mode"] in {"PRE_OPEN", "LIVE", "CLOSING", "CLOSED", "HOLIDAY", "UNKNOWN"}


def at(day, hh, mm):
    return datetime(2026, 10, day, hh, mm, tzinfo=IST)


@pytest.mark.parametrize("when,expected", [
    (at(6, 8, 30), "PRE_OPEN"), (at(6, 9, 5), "PRE_OPEN"), (at(6, 9, 15), "LIVE"), (at(6, 12, 0), "LIVE"),
    # T-360: CAS era (since 3 Aug 2026): closing window 15:05-15:15, closing auction 15:15-15:40 (F&O still trading)
    (at(6, 15, 25), "CLOSING"), (at(6, 15, 30), "CLOSING"), (at(6, 15, 40), "CLOSED"),
    (at(6, 20, 0), "CLOSED"), (at(6, 6, 0), "CLOSED"),
    (at(20, 10, 0), "HOLIDAY"),     # 20 Oct 2026 is in the exchange holiday list
    (at(10, 10, 0), "CLOSED"),      # Saturday
])
def test_session_mode_follows_the_calendar_not_the_browser(when, expected):
    assert session_mode.mode(MarketSessionEngine(), when)["mode"] == expected


def test_session_mode_unknown_when_calendar_unverified_and_countdowns():
    assert session_mode.mode(MarketSessionEngine(), datetime(2027, 3, 1, 10, 0, tzinfo=IST))["mode"] == "UNKNOWN"
    pre = session_mode.mode(MarketSessionEngine(), at(6, 9, 0))
    assert pre["opens_in_seconds"] == 15 * 60 and pre["closes_in_seconds"] is None
    live = session_mode.mode(MarketSessionEngine(), at(6, 15, 0))
    assert live["closes_in_seconds"] == 15 * 60            # T-360: index continuous close 15:15 in the CAS era
    auction = session_mode.mode(MarketSessionEngine(), at(6, 15, 30))
    assert auction["session"] == "CLOSING_AUCTION" and auction["closes_in_seconds"] == 10 * 60   # F&O close 15:40
    july = session_mode.mode(MarketSessionEngine(), datetime(2026, 7, 30, 15, 0, tzinfo=IST))
    assert july["closes_in_seconds"] == 30 * 60            # pre-CAS era keeps the 15:30 close


def test_wiring_and_display_only_js():
    root = Path(__file__).resolve().parents[1]
    assert "'alert-acks'" in (root / "api.py").read_text(encoding="utf-8")
    assert "build_alert_acks_router" in (root / "api.py").read_text(encoding="utf-8")
    assert "'alert-acks.js'" in (root.parent / "athena/app/client/lib/orchestrator-routes.cjs").read_text(encoding="utf-8")
    assert '<script src="/alert-acks.js"></script>' in (DASH / "index.html").read_text(encoding="utf-8")
    js = (DASH / "alert-acks.js").read_text(encoding="utf-8")
    for banned in ("innerHTML", "insertAdjacentHTML", "eval(", "MutationObserver", "localStorage", "place_order", "modify_order", "cancel_order"):
        assert banned not in js, banned
    assert "session/mode" in js and "alerts/ack" in js and "alerts/snooze" in js
    assert "d.tier === 'action'" in js          # snooze is only ever offered on ACTION alerts
