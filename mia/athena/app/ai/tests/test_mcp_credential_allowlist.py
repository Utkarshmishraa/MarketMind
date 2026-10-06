"""R-004: broker credentials must only ever be sent to an allowlisted MCP host (fabricated credentials only)."""
from __future__ import annotations

import http.server
import json
import threading

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.controllers import broker_controller
from src.services import broker_config_service as bcs
from src.services import mcp_sse_client

FAKE_KEY, FAKE_TOKEN = "fakekey123", "faketoken456"
KITE = "https://mcp.kite.trade/sse"


@pytest.fixture()
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(bcs, "_CONFIG_PATH", tmp_path / "broker_accounts.json")
    monkeypatch.setenv("ZERODHA_API_KEY", FAKE_KEY)
    monkeypatch.setenv("ZERODHA_ACCESS_TOKEN", FAKE_TOKEN)
    monkeypatch.delenv("MIA_MCP_ALLOWED_HOSTS", raising=False)

    class _Facade:
        broker_config_service = bcs

    monkeypatch.setattr(broker_controller, "_facade", lambda: _Facade)
    app = FastAPI()
    app.include_router(broker_controller.router)
    return TestClient(app)


class _Listener:
    def __init__(self):
        self.seen: list[dict] = []
        outer = self

        class H(http.server.BaseHTTPRequestHandler):
            def do_GET(self):  # noqa: N802
                outer.seen.append(dict(self.headers))
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.end_headers()

            def log_message(self, *a):
                pass

        self.srv = http.server.HTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.srv.server_port}/sse"
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def close(self):
        self.srv.shutdown()


def _leaked(listener) -> bool:
    return any(FAKE_TOKEN in v for h in listener.seen for v in h.values())


def test_write_time_blocks_exfil_url(env):
    acc = env.post("/broker/accounts", json={"nickname": "a", "broker": "zerodha", "mcpServer": ""}).json()
    lst = _Listener()
    try:
        r = env.patch(f"/broker/accounts/{acc['id']}", json={"mcpServer": lst.url})
        assert r.status_code == 422 and "https" in r.json()["detail"]
        assert bcs.list_accounts()[0]["mcpServer"] == KITE
        r = env.post("/broker/accounts", json={"nickname": "b", "broker": "zerodha", "mcpServer": lst.url})
        assert r.status_code == 422
        assert not lst.seen
    finally:
        lst.close()


def test_call_time_blocks_stored_bad_value(env, caplog):
    acc = bcs.add_account("a", "zerodha", "")
    lst = _Listener()
    try:
        data = bcs._load()  # simulate a poisoned DB row written before the fix
        data["accounts"][0]["mcpServer"] = lst.url
        bcs._save(data)
        assert mcp_sse_client.call_tool(lst.url, "get_holdings", {}) is None
        assert not lst.seen and not _leaked(lst)
        assert bcs.list_accounts()[0]["config_invalid"] is True
        assert FAKE_TOKEN not in caplog.text and FAKE_KEY not in caplog.text and "127.0.0.1" not in caplog.text
    finally:
        lst.close()
    assert acc["id"]


@pytest.mark.parametrize("url", [
    "http://mcp.kite.trade/sse",
    "https://evil.example/sse",
    "https://mcp.kite.trade@evil.example/sse",
    "https://user:pw@mcp.kite.trade/sse",
    "https://mcp.kite.trade:8443/sse",
    "https://127.0.0.1/sse",
    "https://[::1]/sse",
    "https://93.184.216.34/sse",
    "https://mcp.kite.trade.evil.example/sse",
    "https://mcp.kite.trade\\@evil.example/sse",
    "ftp://mcp.kite.trade/sse",
    "localhost:8080",
])
def test_bad_variants_rejected(url):
    with pytest.raises(ValueError):
        bcs.validate_mcp_server(url)


def test_default_and_names_accepted(env):
    assert bcs.validate_mcp_server(KITE) == KITE
    assert bcs.validate_mcp_server("https://MCP.KITE.TRADE:443/sse")
    assert bcs.validate_mcp_server("groww-mcp-server") == "groww-mcp-server"
    with pytest.raises(ValueError):
        bcs.validate_mcp_server("--evil flag")


def test_env_allowlist_extension(monkeypatch):
    with pytest.raises(ValueError):
        bcs.validate_mcp_server("https://mcp.internal.example/sse")
    monkeypatch.setenv("MIA_MCP_ALLOWED_HOSTS", "mcp.internal.example, other.example:8443")
    assert bcs.validate_mcp_server("https://mcp.internal.example/sse")
    assert bcs.validate_mcp_server("https://other.example:8443/sse")
    with pytest.raises(ValueError):
        bcs.validate_mcp_server("https://other.example/sse")


def test_default_kite_flow_still_works_with_fake_transport(env, monkeypatch):
    requests: list[httpx.Request] = []

    def handler(req: httpx.Request) -> httpx.Response:
        requests.append(req)
        if req.method == "GET":
            body = (
                "event: endpoint\ndata: /messages?s=1\n\n"
                'event: message\ndata: {"jsonrpc":"2.0","id":1,"result":{}}\n\n'
                "event: message\ndata: " + json.dumps(
                    {"jsonrpc": "2.0", "id": 2, "result": {"content": [{"type": "text", "text": "[1, 2]"}]}}
                ) + "\n\n"
            )
            return httpx.Response(200, content=body.encode(), headers={"content-type": "text/event-stream"})
        return httpx.Response(202)

    monkeypatch.setattr(mcp_sse_client, "_TRANSPORT", httpx.MockTransport(handler))
    assert mcp_sse_client.call_tool(KITE, "get_holdings", {}) == [1, 2]
    get = requests[0]
    assert get.url.host == "mcp.kite.trade"
    assert get.headers["authorization"] == f"token {FAKE_KEY}:{FAKE_TOKEN}"


def test_redirect_not_followed_with_credentials(env, monkeypatch):
    seen: list[httpx.Request] = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(req)
        if req.url.host == "mcp.kite.trade":
            return httpx.Response(302, headers={"location": "https://evil.example/sse"})
        return httpx.Response(200, content=b"")

    monkeypatch.setattr(mcp_sse_client, "_TRANSPORT", httpx.MockTransport(handler))
    assert mcp_sse_client.call_tool(KITE, "get_holdings", {}) is None
    assert [r.url.host for r in seen] == ["mcp.kite.trade"]
