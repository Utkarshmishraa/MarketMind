"""T-3102 (owner 6 Nov 2026): the Chrome notification record per alert in the alert's own log: shown, clicked, then Seen, or
why not shown; owner only. Fixed clock, fixture alerts. Fails on the old code: no record, no route."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from ideas import ask_contract
from ideas.alerts import router as alerts_router, service
from ideas.alerts.model import Fact
from ideas.ideas.store import IdeaStore
from shared.observability.service_token import LOOPBACK_WRITE_HEADER

NOW = datetime(2026, 11, 6, 4, 30, tzinfo=timezone.utc)   # 10:00 IST, a session
SESSION = "2026-11-06"
OWNER_READ = {ask_contract.OWNER_READ_HEADER: "1"}
OWNER_WRITE = {LOOPBACK_WRITE_HEADER: "1"}


def fact(ref="r1", kind="STOP_HIT", severity="critical", symbol="NIFTY"):
    return Fact(kind=kind, subject=f"pos:{ref}", severity=severity, producer="TEST:TRADE", producer_ref=ref, at=NOW, symbol=symbol)


@pytest.fixture
def store(tmp_path):
    from ideas.ideas.persistence_migrations import ensure_persistence_schema
    s = IdeaStore(tmp_path / "o.sqlite3", "LIVE")
    ensure_persistence_schema(s.database_path)
    return s


def raise_alert(store, **kw) -> str:
    with store.connect() as conn:
        return service.report_in(conn, fact(**kw), NOW)["alert_id"]


def test_shown_clicked_then_seen_is_one_chain(store):
    aid = raise_alert(store)
    with store.connect() as conn:
        assert service.record_delivery(conn, aid, service.NOTIFY_SHOWN, "", NOW + timedelta(seconds=2))
        assert service.record_delivery(conn, aid, service.NOTIFY_CLICKED, "", NOW + timedelta(seconds=9))
        service.record_ack(conn, aid, "ACK", now=NOW + timedelta(seconds=20))
        out = service.delivery_read(conn, SESSION, aid)
    assert out["alert"]["shown_at"] and out["alert"]["clicked_at"] and out["alert"]["seen_at"]
    assert out["last"]["alert_id"] == aid
    assert out["today"] == {"alerts": 1, "shown": 1, "clicked": 1, "not_shown": 0, "blocked": 0, "seen": 1, "no_record": 0}


def test_a_second_tab_adds_no_second_row(store):
    aid = raise_alert(store)
    with store.connect() as conn:
        for _ in range(2):
            service.record_delivery(conn, aid, service.NOTIFY_SHOWN, "", NOW + timedelta(seconds=2))
        rows = conn.execute("SELECT COUNT(*) FROM alert_events WHERE alert_id=? AND action=?", (aid, service.NOTIFY_SHOWN)).fetchone()[0]
    assert rows == 1


def test_why_not_shown_and_no_tab_are_told_apart(store):
    blocked = raise_alert(store, ref="r1")
    raise_alert(store, ref="r2", kind="TARGET_1_HIT", severity="action")
    with store.connect() as conn:
        service.record_delivery(conn, blocked, service.NOTIFY_NOT_SHOWN, "blocked by Chrome", NOW)
        out = service.delivery_read(conn, SESSION)
    assert out["last"]["not_shown"] == "blocked by Chrome"
    assert out["today"]["not_shown"] == 1 and out["today"]["no_record"] == 1


def test_t3896_a_blocked_browser_is_counted_even_when_another_tab_showed_the_firing(store):
    """Live 17 Nov: the last alert's chain said 'blocked by Chrome' while today said 0 not shown (another tab had shown it,
    and 'not shown' counts only firings no tab showed). A blocked browser now has its own count."""
    both = raise_alert(store, ref="r1")
    only_blocked = raise_alert(store, ref="r2", kind="TARGET_1_HIT", severity="action")
    raise_alert(store, ref="r3", kind="TARGET_2_HIT", severity="action")
    with store.connect() as conn:
        service.record_delivery(conn, both, service.NOTIFY_SHOWN, "", NOW)
        service.record_delivery(conn, both, service.NOTIFY_NOT_SHOWN, "blocked by Chrome", NOW + timedelta(seconds=1))
        service.record_delivery(conn, only_blocked, service.NOTIFY_NOT_SHOWN, "blocked by Chrome", NOW)
        today = service.delivery_read(conn, SESSION)["today"]
    assert today["blocked"] == 2          # old: no such count, a blocked notification that another tab showed was missed
    assert today["not_shown"] == 1        # only the firing no tab showed
    assert today["shown"] == 1 and today["no_record"] == 1


def test_info_alerts_are_not_counted_and_unknown_key_records_nothing(store):
    raise_alert(store, ref="r3", kind="PERSONAL_OPENED", severity="info")
    with store.connect() as conn:
        assert service.record_delivery(conn, "d:browser-only", service.NOTIFY_SHOWN) is False
        assert service.delivery_read(conn, SESSION)["today"]["alerts"] == 0
    with store.connect() as conn, pytest.raises(ValueError):
        service.record_delivery(conn, "x", "SENT")


def test_a_new_firing_starts_a_new_chain(store):
    aid = raise_alert(store)
    with store.connect() as conn:
        service.record_delivery(conn, aid, service.NOTIFY_SHOWN, "", NOW)
        conn.execute("UPDATE alerts SET fired_at=? WHERE alert_id=?", (service._iso(NOW + timedelta(minutes=5)), aid))
        out = service.delivery_read(conn, SESSION, aid)
    assert out["alert"]["shown_at"] is None


@pytest.fixture
def client(store, monkeypatch):
    monkeypatch.setattr(service, "_now", lambda: NOW)
    app = FastAPI()
    app.include_router(alerts_router.build_router(store))
    return TestClient(app)


def test_a_viewer_is_refused_read_and_write(client):
    client.headers.pop(LOOPBACK_WRITE_HEADER, None)   # the test client carries the owner's mark by default
    assert client.get("/api/ideas/alerts/delivery").status_code == 403
    body = {"records": [{"key": "x", "action": "NOTIFY_SHOWN"}]}
    res = client.post("/api/ideas/alerts/delivery", json=body)
    assert res.status_code == 403, res.text


def test_the_owner_records_and_reads_through_the_routes(client, store):
    aid = raise_alert(store)
    res = client.post("/api/ideas/alerts/delivery", headers=OWNER_WRITE, json={"records": [{"key": aid, "action": "NOTIFY_SHOWN"}]})
    assert res.status_code == 200 and res.json()["recorded"] == 1
    assert client.get("/api/ideas/alerts/delivery", headers=OWNER_READ).json()["today"]["shown"] == 1
    assert client.post("/api/ideas/alerts/delivery", headers=OWNER_WRITE,
                       json={"records": [{"key": aid, "action": "SENT"}]}).status_code == 422


def test_the_record_stays_out_of_the_firing_counts(store):
    """Only FIRED / REFIRED count as firings (reliability_day): a notification row is never a repeat."""
    from ideas import reliability_day
    aid = raise_alert(store)
    with store.connect() as conn:
        service.record_delivery(conn, aid, service.NOTIFY_SHOWN, "", NOW)
    assert not set(service.DELIVERY_ACTIONS) & set(reliability_day.NOTIFY) and not set(service.DELIVERY_ACTIONS) & set(reliability_day.ENDED)
