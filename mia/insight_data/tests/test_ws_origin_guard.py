"""T-214: insight_data /ws/live refuses a foreign Origin (1008); shared web_guard Host/Origin helpers (F-2, F-5).
SIMULATED Kite data only; no network."""
import pytest
from fastapi import FastAPI, WebSocket
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from insight_data import api as insight_api
from insight_data.snapshots import SnapshotStore
from insight_data.tests.test_providers import router  # noqa: F401  (fixture)
from insight_data.providers import KITE
from market_observability import web_guard


@pytest.fixture
def insight_client(router, monkeypatch, tmp_path):  # noqa: F811
    monkeypatch.setattr(insight_api, "credentials", lambda: ("key", "token"))
    app = insight_api.create_app(data=router.providers[KITE].data, store=SnapshotStore(tmp_path / "s.db"),
                                 record=False, sources=router)
    return TestClient(app)


@pytest.mark.parametrize("origin", ["http://evil.example", "null", "http://localhost:4174"])
def test_live_refuses_foreign_origin(insight_client, origin):
    with pytest.raises(WebSocketDisconnect) as exc:
        with insight_client.websocket_connect("/ws/live", headers={"Origin": origin}) as ws:
            ws.receive_json()
    assert exc.value.code == 1008


@pytest.mark.parametrize("headers", [{"Origin": "http://localhost:4173"}, {"Origin": "http://127.0.0.1:4173"},
                                     {"Origin": "http://localhost:3000"}, {}])
def test_live_accepts_insight_ui_mia_ui_and_non_browser(insight_client, headers):
    with insight_client.websocket_connect("/ws/live", headers=headers) as ws:
        assert ws.receive_json()["type"] == "heartbeat"


def test_hostname_and_allowed_hosts(monkeypatch):
    assert web_guard.hostname("LocalHost:8000") == "localhost"
    assert web_guard.hostname("[::1]:8001") == "[::1]"
    assert web_guard.hostname("127.0.0.1") == "127.0.0.1"
    monkeypatch.setenv("MIA_ALLOWED_HOSTS", "mia.lan")
    hosts = web_guard.allowed_hosts({"http://box.local:3000"})
    assert {"127.0.0.1", "localhost", "[::1]", "mia.lan", "box.local"} <= hosts
    assert "evil.example" not in hosts


def test_foreign_host_only_for_browser_requests():
    hosts = web_guard.allowed_hosts()
    assert web_guard.is_foreign_host({"host": "evil.example:8000", "sec-fetch-site": "same-origin"}, hosts)
    assert web_guard.is_foreign_host({"host": "evil.example:8000", "origin": "http://evil.example:8000"}, hosts)
    assert not web_guard.is_foreign_host({"host": "localhost:8000", "sec-fetch-site": "same-origin"}, hosts)
    assert not web_guard.is_foreign_host({"host": "[::1]:8000", "sec-fetch-mode": "cors"}, hosts)
    assert not web_guard.is_foreign_host({"host": "mia-athena:8000"}, hosts)  # server-to-server, curl
    assert not web_guard.is_foreign_host({}, hosts)


def _guarded_app():
    app = FastAPI()
    web_guard.install_cross_site_guard(app)

    @app.get("/data")
    async def data():
        return {"ok": True}

    @app.websocket("/ws")
    async def ws_route(ws: WebSocket):
        if await web_guard.refuse_cross_site_websocket(ws):
            return
        await ws.accept()
        await ws.send_json({"ok": True})
        await ws.close()

    return app


def test_host_guard_is_opt_in(monkeypatch):
    rebound = {"Host": "evil.example:8000", "Sec-Fetch-Site": "same-origin"}
    monkeypatch.delenv("MIA_HOST_GUARD", raising=False)
    assert TestClient(_guarded_app()).get("/data", headers=rebound).status_code == 200
    monkeypatch.setenv("MIA_HOST_GUARD", "on")
    client = TestClient(_guarded_app(), base_url="http://127.0.0.1:8000")
    assert client.get("/data", headers=rebound).status_code == 403
    assert client.get("/data", headers={"Sec-Fetch-Site": "same-origin"}).status_code == 200      # 127.0.0.1
    assert client.get("/data", headers={"Host": "localhost:8000", "Origin": "http://localhost:3000"}).status_code == 200
    assert client.get("/data", headers={"Host": "mia-athena:8000"}).status_code == 200            # no browser headers


def test_websocket_uses_the_apps_configured_origins(monkeypatch):
    monkeypatch.setenv("MIA_ALLOWED_ORIGINS", "http://box.local:3000")
    client = TestClient(_guarded_app())
    with client.websocket_connect("/ws", headers={"Origin": "http://box.local:3000"}) as ws:
        assert ws.receive_json() == {"ok": True}
    with pytest.raises(WebSocketDisconnect) as exc:
        with client.websocket_connect("/ws", headers={"Origin": "http://evil.example"}) as ws:
            ws.receive_json()
    assert exc.value.code == 1008
