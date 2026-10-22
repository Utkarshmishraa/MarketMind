"""R-088 / T-310 / T-311: the Orchestrator's loopback proxies for the engine's scanner and per-stock indicators.
Display only: GET-only, symbol validation, engine down -> 200 with engine: UNREACHABLE. No network: httpx is faked where the
engine should answer."""

import httpx
import pytest

from orchestrator import loopback_url, signal_router
from orchestrator.tests.test_signal_router import Harness, cfg_file  # noqa: F401  (fixture re-export)


class FakeReply:
    def __init__(self, status, body):
        self.status_code, self._body = status, body

    def json(self):
        if isinstance(self._body, Exception):
            raise self._body
        return self._body


def fake_httpx(monkeypatch, status=200, body=None, raises=None):
    calls = []

    class Client:
        def __init__(self, **kw):
            calls.append(("init", kw))

        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

        async def get(self, url, **kw):
            calls.append(("get", url))
            if raises is not None:
                raise raises
            return FakeReply(status, body)

    # T-1381: the router builds its client through loopback_url.service_client (shared TLS context)
    monkeypatch.setattr(loopback_url, "service_client", lambda timeout, **kw: Client(timeout=timeout, **kw))
    return calls


SCANNER_BODY = {"as_of": "2026-10-06T10:15:02+05:30", "session_open": True, "mode": "observe", "thresholds": {}, "universe": 1,
                "ticking": 1, "stale": False, "reason": None, "context": [], "counts": {"rising": 1}, "rising": [{"symbol": "ABC"}],
                "falling": [], "breakouts": [], "breakdowns": []}


def test_scanner_proxy_reports_unreachable_engine_as_200_with_a_stale_shaped_body(tmp_path, cfg_file):
    h = Harness(tmp_path, cfg_file("observe"))
    reply = h.call("GET", "/api/orchestrator/scanner")
    body = reply.json()
    assert reply.status_code == 200 and body["engine"] == "UNREACHABLE" and body["stale"] is True
    assert body["reason"] == "ENGINE_UNREACHABLE" and body["rising"] == [] and body["falling"] == []
    assert body["counts"] == {"rising": 0, "falling": 0, "flat": 0, "breakout": 0, "breakdown": 0}
    assert body["as_of"].endswith("+05:30")


def test_scanner_proxy_passes_the_engine_body_through(tmp_path, cfg_file, monkeypatch):
    calls = fake_httpx(monkeypatch, 200, SCANNER_BODY)
    h = Harness(tmp_path, cfg_file("observe"))
    reply = h.call("GET", "/api/orchestrator/scanner")
    assert reply.status_code == 200 and reply.json() == SCANNER_BODY
    assert ("get", "http://engine.invalid/scanner") in calls


@pytest.mark.parametrize("engine_reply", [(500, {"x": 1}), (200, ValueError("not json")), (200, ["not", "a", "dict"])])
def test_scanner_proxy_treats_a_broken_engine_as_unreachable(tmp_path, cfg_file, monkeypatch, engine_reply):
    fake_httpx(monkeypatch, *engine_reply)
    reply = Harness(tmp_path, cfg_file("observe")).call("GET", "/api/orchestrator/scanner")
    assert reply.status_code == 200 and reply.json()["engine"] == "UNREACHABLE"


def test_scanner_proxy_engine_transport_error(tmp_path, cfg_file, monkeypatch):
    fake_httpx(monkeypatch, raises=httpx.ConnectError("refused"))
    reply = Harness(tmp_path, cfg_file("observe")).call("GET", "/api/orchestrator/scanner")
    assert reply.status_code == 200 and reply.json()["reason"] == "ENGINE_UNREACHABLE"


def test_indicators_proxy_unreachable_engine(tmp_path, cfg_file):
    reply = Harness(tmp_path, cfg_file("observe")).call("GET", "/api/orchestrator/indicators/abc")
    body = reply.json()
    assert reply.status_code == 502 and body["engine"] == "UNREACHABLE" and body["symbol"] == "ABC"


def test_indicators_proxy_uppercases_validates_and_forwards(tmp_path, cfg_file, monkeypatch):
    payload = {"symbol": "M&M", "instrument_token": 7}
    calls = fake_httpx(monkeypatch, 200, payload)
    h = Harness(tmp_path, cfg_file("observe"))
    reply = h.call("GET", "/api/orchestrator/indicators/m%26m")
    assert reply.status_code == 200 and reply.json() == payload
    assert ("get", "http://engine.invalid/indicators/M%26M") in calls
    ok = h.call("GET", "/api/orchestrator/indicators/BAJAJ-AUTO")
    assert ok.status_code == 200
    n_before = len(calls)
    for bad in ("bad%20sym", "NIFTY%2050", "A" * 41, "x;y", "..%5Cetc", "a%3Fb"):
        r = h.call("GET", f"/api/orchestrator/indicators/{bad}")
        assert r.status_code == 422 and r.json()["error"] == "INVALID_SYMBOL", bad
    assert len(calls) == n_before                                  # an invalid symbol never reaches the engine


def test_indicators_proxy_passes_404_through_and_hides_other_engine_errors(tmp_path, cfg_file, monkeypatch):
    fake_httpx(monkeypatch, 404, {"error": "UNKNOWN_SYMBOL", "symbol": "NOPE"})
    reply = Harness(tmp_path, cfg_file("observe")).call("GET", "/api/orchestrator/indicators/NOPE")
    assert reply.status_code == 404 and reply.json()["error"] == "UNKNOWN_SYMBOL"
    fake_httpx(monkeypatch, 500, {"detail": "boom"})
    reply = Harness(tmp_path, cfg_file("observe")).call("GET", "/api/orchestrator/indicators/ABC")
    assert reply.status_code == 502


def test_proxies_are_get_only(tmp_path, cfg_file):
    h = Harness(tmp_path, cfg_file("observe"))
    assert h.call("POST", "/api/orchestrator/scanner", json={}).status_code == 405
    assert h.call("POST", "/api/orchestrator/indicators/ABC", json={}).status_code == 405
    assert h.call("DELETE", "/api/orchestrator/scanner").status_code == 405


def test_full_app_serves_the_proxies(tmp_path, monkeypatch):
    monkeypatch.setenv("SIGNAL_ENGINE_URL", "http://127.0.0.1:9")          # nothing listens there
    from fastapi.testclient import TestClient
    from orchestrator.api import create_app
    from orchestrator.tests.test_runtime import make_settings
    with TestClient(create_app(make_settings(tmp_path / "orchestrator.sqlite3", insight=False))) as client:
        scan = client.get("/api/orchestrator/scanner")
        assert scan.status_code == 200 and scan.json()["engine"] == "UNREACHABLE" and scan.json()["rising"] == []
        assert client.get("/api/orchestrator/indicators/ABC").status_code == 502
        assert client.get("/api/orchestrator/indicators/not valid").status_code == 422
