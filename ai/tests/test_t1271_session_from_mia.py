"""T-1271 / G9: MIA owns the market calendar. The server's Start AI relay sends today's answer with POST /v1/model/warm:
not a trading day (or unknown) clears today's keep-alive end, session_until sets it, a trading day without it keeps the
end the host watchdog told (`ai-router warm --until`); a start also clears the host's `mm ai off` marker. Fails on the
old AIAD: a Start AI on an NSE holiday (a weekday) without MIA's answer kept the model to 15:45 by AIAD's weekday rule,
and the marker stayed, so the watchdog kept the model off for the day although the owner had started it."""
import threading
from datetime import UTC, datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from aiad.api.app import create_app
from aiad.api.model_warm import ModelWarmer
from aiad.core.warm import DEFAULT_IDLE_KEEP_ALIVE, session_keep_alive, set_session_until
from aiad.security.clients import create_client
from aiad.storage.db import connect, migrate

IST = timezone(timedelta(hours=5, minutes=30))
HOLIDAY_10AM = datetime(2026, 11, 10, 10, 0, tzinfo=IST)   # Tuesday, NSE holiday (core/config/market_calendar.json)
MONDAY_10AM = datetime(2026, 11, 9, 10, 0, tzinfo=IST)


@pytest.fixture
def svc(tmp_path, monkeypatch):
    monkeypatch.setenv("AIAD_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.delenv("AIAD_KEEP_ALIVE", raising=False)
    db = tmp_path / "svc.sqlite3"
    c = connect(db)
    migrate(c)
    token = create_client(c, "mia")
    c.close()
    seen = []
    done = threading.Event()
    clock = {"at": HOLIDAY_10AM}

    def fake_warm():
        seen.append(session_keep_alive(clock["at"]))   # what the real warm() would send to Ollama
        done.set()
        return {"status": "loaded", "model": "qwen3.5:9b"}
    warmer = ModelWarmer(fake_warm, lambda: [], now=lambda: datetime(2026, 11, 10, 4, 30, tzinfo=UTC), min_interval=0)
    client = TestClient(create_app("ui-session-token", db_path=db, model_warmer=warmer), base_url="http://127.0.0.1:8766")
    return client, {"Authorization": f"Bearer {token}"}, warmer, seen, tmp_path / "data", clock


def test_start_ai_on_a_holiday_is_idle_even_after_a_stale_end(svc):
    client, auth, warmer, seen, _, _ = svc
    set_session_until("2026-11-10", "15:45")             # whatever was stored, MIA's holiday answer wins
    r = client.post("/v1/model/warm", headers=auth, json={"session_day": "2026-11-10", "trading_day": False})
    assert r.status_code == 202
    warmer.join(5)
    assert seen == [DEFAULT_IDLE_KEEP_ALIVE]


def test_unknown_day_fails_closed(svc):
    client, auth, warmer, seen, _, _ = svc
    set_session_until("2026-11-10", "15:45")
    assert client.post("/v1/model/warm", headers=auth, json={"session_day": "2026-11-10", "trading_day": None}).status_code == 202
    warmer.join(5)
    assert seen == [DEFAULT_IDLE_KEEP_ALIVE]


def test_trading_day_with_session_until_or_the_watchdogs_end(svc):
    client, auth, warmer, seen, _, clock = svc
    clock["at"] = MONDAY_10AM
    assert client.post("/v1/model/warm", headers=auth,
                       json={"session_day": "2026-11-09", "trading_day": True, "session_until": "15:45"}).status_code == 202
    warmer.join(5)
    set_session_until("2026-11-09", "15:30")             # e.g. told by the watchdog; a relay without an end keeps it
    assert client.post("/v1/model/warm", headers=auth, json={"session_day": "2026-11-09", "trading_day": True}).status_code == 202
    warmer.join(5)
    assert seen == ["20700s", "19800s"]   # T-2459: the time left to the told end (15:45, then the 15:30 the watchdog told)
    clock["at"] = MONDAY_10AM.replace(hour=15, minute=20)
    assert client.post("/v1/model/warm", headers=auth, json={"session_day": "2026-11-09", "trading_day": True}).status_code == 202
    warmer.join(5)
    assert seen[-1] == "600s"                              # cut to the 15:30 end the watchdog told


def test_start_ai_without_a_body_still_works_and_bad_values_are_refused(svc):
    client, auth, warmer, seen, _, _ = svc
    assert client.post("/v1/model/warm", headers=auth, json={"session_day": "10-11-2026"}).status_code == 422
    assert client.post("/v1/model/warm", headers=auth,
                       json={"session_day": "2026-11-10", "trading_day": True, "session_until": "3pm"}).status_code == 422
    assert client.post("/v1/model/warm", headers=auth).status_code == 202
    warmer.join(5)
    assert seen == [DEFAULT_IDLE_KEEP_ALIVE]             # nobody told AIAD about today: idle, no weekday rule


def test_start_ai_clears_the_manual_off_marker(svc):
    client, auth, warmer, _, data, _ = svc
    data.mkdir(parents=True, exist_ok=True)
    (data / "ai-manual-off").write_text('{"day": "2026-11-10"}', encoding="ascii")
    assert client.post("/v1/model/warm", headers=auth, json={"session_day": "2026-11-10", "trading_day": True}).status_code == 202
    warmer.join(5)
    assert not (data / "ai-manual-off").exists()
