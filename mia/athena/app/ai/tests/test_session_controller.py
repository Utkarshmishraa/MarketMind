"""Session control: daily operator checks, notes and reference screenshots (SIMULATED data only)."""
import base64
import sys
from pathlib import Path

from fastapi.testclient import TestClient

REPO_ROOT = Path(__file__).resolve().parents[3]
AI_APP_ROOT = Path(__file__).resolve().parents[1]
for candidate in (REPO_ROOT, AI_APP_ROOT):
    if str(candidate) not in sys.path:
        sys.path.insert(0, str(candidate))

from src.app_factory import create_app  # noqa: E402

PNG = base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"SIMULATED" * 30).decode()


def _client(monkeypatch, tmp_path):
    from src.controllers import session_controller as sc
    monkeypatch.setattr(sc, "_base_dir", lambda: tmp_path / "session")
    monkeypatch.setattr(sc, "_cache", {"at": None, "inputs": None})   # T-451: no 15 s reuse across tests
    monkeypatch.setattr(sc, "_orchestrator", lambda path: {"/api/orchestrator/status": {"mode": "SHADOW"},
                                                           "/api/orchestrator/inbox": {"forwarding_enabled": False},
                                                           "/health": {"platform": "healthy", "tracker": "healthy"}}.get(path))
    return TestClient(create_app())


def test_today_reports_checks_without_changing_anything(monkeypatch, tmp_path):
    body = _client(monkeypatch, tmp_path).get("/session/today").json()
    checks = {c["name"]: c["status"] for c in body["checks"]}
    assert checks["Trading mode SHADOW"] == "PASS" and checks["Telegram forwarding OFF"] == "PASS"
    assert checks["Services"] == "PASS" and "never changes trading mode" in body["read_only"]


def test_orchestrator_read_uses_shared_internal_service_url(monkeypatch):
    from src.controllers import session_controller as sc

    monkeypatch.delenv("ORCHESTRATOR_API_BASE_URL", raising=False)
    monkeypatch.setenv("ORCHESTRATOR_URL", "http://orchestrator:8001/")
    requested = []

    class Response:
        status_code = 200

        @staticmethod
        def json():
            return {"orchestrator": "healthy"}

    monkeypatch.setattr(sc.httpx, "get", lambda url, timeout: (requested.append((url, timeout)) or Response()))

    assert sc._orchestrator("/health") == {"orchestrator": "healthy"}
    assert requested == [("http://orchestrator:8001/health", 4.0)]


def test_notes_confirmations_and_screenshots_are_recorded(monkeypatch, tmp_path):
    client = _client(monkeypatch, tmp_path)
    assert client.post("/session/notes", json={"text": "SIMULATED: stale pill on BANKNIFTY", "category": "price"}).status_code == 200
    assert client.post("/session/confirm", json={"step": "zerodha_login"}).status_code == 200
    assert client.post("/session/confirm", json={"step": "approve_trades"}).status_code == 422
    shot = client.post("/session/screenshots", json={"image_base64": PNG, "received_at": "2026-10-05T09:31:00+05:30",
                                                     "symbol": "infy"})
    assert shot.status_code == 200 and shot.json()["symbol"] == "INFY" and not shot.json()["capture_uncertainty"]
    again = client.post("/session/screenshots", json={"image_base64": PNG, "received_at": "2026-10-05T09:31:00+05:30"})
    assert again.json()["duplicate"] is True
    bad = client.post("/session/screenshots", json={"image_base64": base64.b64encode(b"GIF89a" * 30).decode(),
                                                    "received_at": "2026-10-05T09:31:00+05:30"})
    assert bad.status_code == 422
    assert client.get("/session/notes").json()["items"][0]["category"] == "price"


def test_recorder_check_is_not_a_failure_after_its_scheduled_stop():
    """FT-24: a stale recorder log after 15:35 IST reads PASS (stopped as scheduled); in hours it still FAILs."""
    from datetime import datetime
    from src.controllers.session_controller import IST, _recorder_check
    after = _recorder_check(datetime(2026, 10, 5, 17, 0, tzinfo=IST), 8013)
    assert after["status"] == "PASS" and "Stopped as scheduled" in after["detail"]
    assert _recorder_check(datetime(2026, 10, 5, 11, 0, tzinfo=IST), 8013)["status"] == "FAIL"
    assert _recorder_check(datetime(2026, 10, 5, 11, 0, tzinfo=IST), 30)["status"] == "PASS"
    assert _recorder_check(datetime(2026, 10, 5, 7, 0, tzinfo=IST), None)["status"] == "UNKNOWN"


def test_settings_database_size_is_human_readable():
    """FT-33: 236318720 bytes reads '225.4 MB', not a raw byte count."""
    from src.services.domain_views import _human_bytes
    assert _human_bytes(236318720) == "225.4 MB"
    assert _human_bytes(0) == "0 B" and _human_bytes(None) == "0 B" and _human_bytes(2048) == "2.0 KB"
