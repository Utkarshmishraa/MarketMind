"""T-089: the server refuses cross-site writes but not its own UI (the research URL fetch it once also guarded is retired)."""
import sys
from pathlib import Path

from fastapi.testclient import TestClient

AI_APP_ROOT = Path(__file__).resolve().parents[1]
for candidate in (AI_APP_ROOT,):
    if str(candidate) not in sys.path:
        sys.path.insert(0, str(candidate))

from src.app_factory import create_app  # noqa: E402


def test_server_refuses_cross_site_writes_but_not_its_own_ui(monkeypatch, tmp_path):
    from src.controllers import session_controller
    monkeypatch.setattr(session_controller, "_base_dir", lambda: tmp_path / "session")
    client = TestClient(create_app())
    assert client.post("/session/notes", json={"text": "SIMULATED"}, headers={"Origin": "https://evil.example"}).status_code == 403
    assert client.post("/session/confirm", json={"step": "health_check"},
                       headers={"Origin": "http://127.0.0.1:3000"}).status_code != 403
