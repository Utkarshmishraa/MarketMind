"""Readiness apart from liveness (4 Nov 2026: `mm start` and the container's healthcheck said "healthy" from
/health/live only, which answers 200 whenever the process runs, so nothing said whether Kite accepted the session or
ticks flowed). /health and /health/ready now carry ``readiness``: kite_auth, ticks_flowing in session, and one state.
Reporting only: always 200 on /health/ready, no restart reads it. Fails on the old code: no ``readiness`` and no route."""
import asyncio

import httpx

from collector import service
from collector.health import readiness


def _cap(state, *, in_session=True, connected=False, stale=None, age=None):
    return {"state": state, "in_session": in_session, "ticker_connected": connected, "ticks_stale": stale,
            "last_tick_age_s": age}


def test_in_session_connected_with_fresh_ticks_is_ready():
    r = readiness({"ws": {"state": "connected"}}, _cap("CAPTURING", connected=True, stale=False, age=0.4))
    assert r["state"] == "READY" and r["kite_auth"] == "OK" and r["ticks_flowing"] is True and r["reasons"] == []


def test_in_session_before_the_kite_login_is_not_ready_and_names_the_login():
    r = readiness({"ws": {"state": "session_invalid"}, "reason": "KITE_SESSION_INVALID"}, _cap("TICKER_DOWN"))
    assert r["state"] == "NOT_READY" and r["kite_auth"] == "INVALID" and r["ticks_flowing"] is False
    assert any("log in to Kite" in x for x in r["reasons"]) and any(x.startswith("NO_TICKS") for x in r["reasons"])


def test_connected_but_stale_ticks_is_not_ready_while_kite_auth_is_ok():
    r = readiness({"ws": {"state": "connected"}}, _cap("CAPTURING", connected=True, stale=True, age=120.0))
    assert r["state"] == "NOT_READY" and r["kite_auth"] == "OK" and r["ticks_flowing"] is False
    assert r["reasons"] == ["NO_TICKS: no tick within the stale limit"]


def test_in_session_reconnecting_without_a_refusal_is_waiting():
    r = readiness({"ws": {"state": "reconnecting"}}, _cap("TICKER_RECONNECTING"))
    assert r["kite_auth"] == "WAITING" and r["state"] == "NOT_READY"


def test_off_market_is_off_market_with_no_tick_expectation():
    r = readiness({"ws": {"state": "idle"}}, _cap("OFF_MARKET", in_session=False, age=60000.0))
    assert r["state"] == "OFF_MARKET" and r["kite_auth"] == "NOT_CHECKED" and r["ticks_flowing"] is None
    assert r["reasons"] == [] and r["last_tick_age_s"] == 60000.0


def test_no_collector_in_session_is_unknown_and_not_ready():
    r = readiness(None, _cap("NO_COLLECTOR"))
    assert r["kite_auth"] == "UNKNOWN" and r["state"] == "NOT_READY" and r["ticks_flowing"] is False


def test_the_ready_route_reports_only_and_live_stays_live(monkeypatch):
    monkeypatch.setattr(service, "capture_open", lambda now, cal: True)    # a fixed answer: in session
    async def run():
        app = service.create_app(None, "gateway.mode: unknown key")
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
            return await c.get("/health/ready"), await c.get("/health"), await c.get("/health/live")

    ready, health, live = asyncio.run(run())
    assert ready.status_code == 200 and ready.json()["kite_auth"] == "UNKNOWN"          # reporting only: never 503
    assert ready.json()["state"] == "NOT_READY" and health.status_code == 503
    assert "readiness" in health.json() and "reporting only" in ready.json()["note"]
    assert live.status_code == 200 and live.json()["status"] == "live"
