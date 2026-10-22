"""T-1271: MIA owns the market calendar. The server's Start AI relay sends today's trading-day answer with
POST /v1/model/warm, and AIAD's keep-alive uses it instead of its own weekday rule; a start also clears the host's
`mm ai off` marker. Fails on the old AIAD: a Start AI on an NSE holiday (a weekday) kept the model to 15:45, and the
marker stayed, so the watchdog kept the model off for the day although the owner had started it."""
import threading
from datetime import UTC, datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from aiad.api.app import create_app
from aiad.api.model_warm import ModelWarmer
from aiad.core import warm as warm_mod
from aiad.core.warm import DEFAULT_IDLE_KEEP_ALIVE, session_keep_alive, set_session_day
from aiad.security.clients import create_client
from aiad.storage.db import connect, migrate

IST = timezone(timedelta(hours=5, minutes=30))
HOLIDAY_10AM = datetime(2026, 11, 10, 10, 0, tzinfo=IST)   # Tuesday, NSE holiday (mia/config/market_calendar.json)


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    monkeypatch.setenv("AIAD_MARKET_WINDOW_IST", "08:55-15:45")
    monkeypatch.delenv("AIAD_KEEP_ALIVE", raising=False)
    warm_mod._session_hint.clear()
    yield
    warm_mod._session_hint.clear()


def test_mia_says_holiday_so_the_keep_alive_is_the_idle_one():
    assert session_keep_alive(HOLIDAY_10AM) == "20700s"            # old rule: a weekday, so warm to 15:45
    set_session_day("2026-11-10", False)
    assert session_keep_alive(HOLIDAY_10AM) == DEFAULT_IDLE_KEEP_ALIVE


def test_unknown_day_fails_closed_and_another_day_falls_back_to_weekdays():
    set_session_day("2026-11-10", None)
    assert session_keep_alive(HOLIDAY_10AM) == DEFAULT_IDLE_KEEP_ALIVE
    assert session_keep_alive(HOLIDAY_10AM + timedelta(days=1)) == "20700s"   # not told about 11 Nov: weekday rule
    set_session_day("2026-11-11", True)
    assert session_keep_alive(HOLIDAY_10AM + timedelta(days=1)) == "20700s"


@pytest.fixture
def svc(tmp_path, monkeypatch):
    monkeypatch.setenv("AIAD_DATA_DIR", str(tmp_path / "data"))
    db = tmp_path / "svc.sqlite3"
    c = connect(db)
    migrate(c)
    token = create_client(c, "mia")
    c.close()
    seen = []
    done = threading.Event()

    def fake_warm():
        seen.append(session_keep_alive(HOLIDAY_10AM))   # what the real warm() would send to Ollama
        done.set()
        return {"status": "loaded", "model": "qwen3.5:9b"}
    warmer = ModelWarmer(fake_warm, lambda: [], now=lambda: datetime(2026, 11, 10, 4, 30, tzinfo=UTC))
    client = TestClient(create_app("ui-session-token", db_path=db, model_warmer=warmer), base_url="http://127.0.0.1:8766")
    return client, {"Authorization": f"Bearer {token}"}, warmer, seen, tmp_path / "data"


def test_start_ai_with_mias_holiday_answer_loads_with_the_idle_keep_alive(svc):
    client, auth, warmer, seen, _ = svc
    r = client.post("/v1/model/warm", headers=auth, json={"session_day": "2026-11-10", "trading_day": False})
    assert r.status_code == 202
    warmer.join(5)
    assert seen == [DEFAULT_IDLE_KEEP_ALIVE]


def test_start_ai_without_a_body_still_works_and_a_bad_day_is_refused(svc):
    client, auth, warmer, seen, _ = svc
    assert client.post("/v1/model/warm", headers=auth, json={"session_day": "10-11-2026"}).status_code == 422
    assert client.post("/v1/model/warm", headers=auth).status_code == 202
    warmer.join(5)
    assert seen == ["20700s"]


def test_start_ai_clears_the_manual_off_marker(svc):
    client, auth, warmer, _, data = svc
    data.mkdir(parents=True, exist_ok=True)
    (data / "ai-manual-off").write_text('{"day": "2026-11-10"}', encoding="ascii")
    assert client.post("/v1/model/warm", headers=auth, json={"session_day": "2026-11-10", "trading_day": True}).status_code == 202
    warmer.join(5)
    assert not (data / "ai-manual-off").exists()
