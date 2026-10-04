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
    monkeypatch.setattr(sc, "_orchestrator", lambda path: {"/api/orchestrator/status": {"mode": "SHADOW"},
                                                           "/api/orchestrator/inbox": {"forwarding_enabled": False},
                                                           "/health": {"platform": "healthy", "tracker": "healthy"}}.get(path))
    return TestClient(create_app())


def test_today_reports_checks_without_changing_anything(monkeypatch, tmp_path):
    body = _client(monkeypatch, tmp_path).get("/session/today").json()
    checks = {c["name"]: c["status"] for c in body["checks"]}
    assert checks["Trading mode SHADOW"] == "PASS" and checks["Telegram forwarding OFF"] == "PASS"
    assert checks["Services"] == "PASS" and "never changes trading mode" in body["read_only"]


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
