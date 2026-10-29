"""T-957 (T-912 #4): The server reads the market regime from its one owner, the Orchestrator, over HTTP.

The server used to classify a volatility regime itself from yfinance ^NSEI (ATR% >= 2% = HIGH), which disagreed with
orchestrator/ideas/regime.py and added a non-Kite NIFTY source. These tests pin the consumer side of the contract
(mia/tests/fixtures/t957_orchestrator_market_regime.json, SIMULATED) and that server no longer computes a regime.
"""
from __future__ import annotations

import ast
import json
from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.services import decision_evidence_service, market_regime

AI_ROOT = Path(__file__).resolve().parents[1]
FIXTURE = AI_ROOT.parent / "tests" / "fixtures" / "t957_orchestrator_market_regime.json"


def _orchestrator(monkeypatch, *, body=None, status=200, error=None):
    seen: list[str] = []

    def fake_get(url, timeout=None):
        seen.append(url)
        if error is not None:
            raise error
        return httpx.Response(status, json=body, request=httpx.Request("GET", url))

    monkeypatch.setenv("ORCHESTRATOR_API_BASE_URL", "http://decisions:8001")
    monkeypatch.setattr(market_regime.httpx, "get", fake_get)
    return seen


def _client():
    from src.api.wealth_routes import router
    app = FastAPI()
    app.include_router(router)
    return TestClient(app)


def _prefix() -> str:
    from src.api.wealth_routes import router
    return router.prefix or ""


def test_consumer_reads_the_contract_fixture(monkeypatch):
    body = json.loads(FIXTURE.read_text(encoding="utf-8"))
    seen = _orchestrator(monkeypatch, body=body)
    got = market_regime.get_current_regime()
    assert seen == ["http://decisions:8001/api/orchestrator/market/regime"]
    assert got["regime"] == "TRENDING_BULLISH" and got["volatilityCategory"] == "HIGH"
    assert got["status"] == "CLOSED" and got["reason"] == body["status_reason"]
    assert got["asOf"] == body["as_of"] and got["source"] == "ORCHESTRATOR"
    assert got["atrPct"] is None and got["niftyClose"] is None   # the server no longer computes them; never fabricated


@pytest.mark.parametrize("kwargs, reason", [
    ({"error": httpx.ConnectError("refused")}, "not reachable"),
    ({"status": 502, "body": {}}, "HTTP 502"),
    ({"body": {"instrument": "NIFTY", "status": "UNAVAILABLE", "reason": "No regime data yet"}}, "No regime data yet"),
])
def test_orchestrator_down_or_empty_is_unavailable_with_a_reason(monkeypatch, kwargs, reason):
    _orchestrator(monkeypatch, **kwargs)
    got = market_regime.get_current_regime()
    assert got["regime"] == "UNAVAILABLE" and got["status"] == "UNAVAILABLE" and reason in got["reason"]


def test_route_relays_the_orchestrator_verdict_and_unavailable(monkeypatch):
    _orchestrator(monkeypatch, body=json.loads(FIXTURE.read_text(encoding="utf-8")))
    client = _client()
    body = client.get(f"{_prefix()}/regime/current").json()
    assert body["regime"] == "TRENDING_BULLISH" and body["asOf"] and body["source"] == "ORCHESTRATOR"
    _orchestrator(monkeypatch, error=httpx.ConnectError("refused"))
    body = client.get(f"{_prefix()}/regime/current").json()
    assert body["regime"] == "UNAVAILABLE" and body["reason"]
    assert client.post(f"{_prefix()}/regime/classify").status_code in (404, 405)   # the compute path is gone


def test_market_evidence_uses_the_orchestrator_label_and_is_absent_when_unavailable(monkeypatch):
    _orchestrator(monkeypatch, body=json.loads(FIXTURE.read_text(encoding="utf-8")))
    monkeypatch.setattr(decision_evidence_service, "_market_cache", (0.0, None))
    monkeypatch.setattr(decision_evidence_service, "_MARKET_CACHE_TTL_SECONDS", 0)
    got = decision_evidence_service.get_market_evidence()
    assert got["label"] == "Trending Bullish" and got["score"] is None and got["source"] == "ORCHESTRATOR"
    assert "volatility high" in got["note"] and got["capturedAt"] == "2026-10-06T09:55:00+00:00"
    _orchestrator(monkeypatch, error=httpx.ConnectError("refused"))
    assert decision_evidence_service.get_market_evidence() is None


def test_server_no_longer_computes_a_regime():
    """No yfinance / ^NSEI / ATR maths in the regime module, and no compute entry point left anywhere in the server."""
    source = (AI_ROOT / "src" / "services" / "market_regime.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    imported = {alias.name.split(".")[0] for node in ast.walk(tree) if isinstance(node, (ast.Import, ast.ImportFrom))
                for alias in node.names} | {(node.module or "").split(".")[0] for node in ast.walk(tree)
                                             if isinstance(node, ast.ImportFrom)}
    assert not imported & {"yfinance", "pandas", "orchestrator"}
    code = source.replace(ast.get_docstring(tree, clean=False) or "", "")   # the docstring explains the history
    assert "^NSEI" not in code and "wilder_indicators" not in code and "INSERT INTO" not in code
    functions = {node.name for node in ast.walk(tree) if isinstance(node, ast.FunctionDef)}
    assert "classify_regime" not in functions
    for path in (AI_ROOT / "src").rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        assert "market_regime import classify_regime" not in text, path
        assert "market_regime_log (captured_at" not in text or path.name == "wealth_db.py", path
