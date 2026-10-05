"""T-214 (F-2): Athena websockets refuse a foreign Origin with 1008; its own UI and non-browser clients connect."""
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

REPO_ROOT = Path(__file__).resolve().parents[3]
AI_APP_ROOT = Path(__file__).resolve().parents[1]
for candidate in (REPO_ROOT, AI_APP_ROOT):
    if str(candidate) not in sys.path:
        sys.path.insert(0, str(candidate))

from src.app_factory import create_app  # noqa: E402
from src.controllers import news_controller  # noqa: E402


@pytest.fixture
def client(monkeypatch):
    # SIMULATED data only: no broker or scan access.
    monkeypatch.setattr(news_controller, "get_ticker_scan_status", lambda: {"state": "SIMULATED"})
    monkeypatch.setattr(news_controller, "get_holdings_readonly", lambda _p: ([{"symbol": "SIMULATED"}], "snapshot", False))
    monkeypatch.setattr(news_controller, "get_live_prices", lambda _s=None: {"source": "none", "prices": []})
    return TestClient(create_app())


@pytest.mark.parametrize("path", ["/ws/portfolio", "/ws/scan-status"])
@pytest.mark.parametrize("origin", ["https://evil.example", "null", "http://localhost:3000.evil.example"])
def test_foreign_origin_is_refused_with_1008(client, path, origin):
    with pytest.raises(WebSocketDisconnect) as exc:
        with client.websocket_connect(path, headers={"Origin": origin}) as ws:
            ws.receive_json()
    assert exc.value.code == 1008


@pytest.mark.parametrize("path,kind", [("/ws/portfolio", "state"), ("/ws/scan-status", "status")])
@pytest.mark.parametrize("headers", [{"Origin": "http://localhost:3000"}, {"Origin": "http://127.0.0.1:3000"}, {}])
def test_own_ui_and_non_browser_clients_connect(client, path, kind, headers):
    with client.websocket_connect(path, headers=headers) as ws:
        assert ws.receive_json()["type"] == kind
